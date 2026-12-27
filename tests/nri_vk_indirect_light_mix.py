"""Verify lamp-separated Vulkan diffuse transport in a room with no direct illumination."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np

from nri_vk_light_mix import ROOT, read_pfm, run


def reference_layer(grid):
    """Independent midpoint quadrature for the left light's unit response.

    The square camera sees only z=0. Integrate over the z=1 reflector,
    rejecting receiver-to-reflector rays crossing either lamp at z=.35.
    The reflector-to-lamp estimator samples the lamp center, as in direct mode.
    """
    step = 6 / grid
    x, y = np.meshgrid((np.arange(grid) + .5) * step - 3, (np.arange(grid) + .5) * step - 3)
    kernel = .16 * .65**2 / (np.pi * (.65**2 + (x + .7)**2 + y**2)**2)
    offsets = ((np.arange(48) + .5) / 24 - 1) * .6 * np.tan(np.deg2rad(26))
    response = np.empty((48, 48, 3))
    for col, px in enumerate(offsets):
        for row, py in enumerate(offsets[::-1]):
            lamp_x = np.abs(.65 * px + .35 * x)
            hidden = (lamp_x > .5) & (lamp_x < .9) & (np.abs(.65 * py + .35 * y) < .2)
            density = 1 / (np.pi * (1 + (x - px)**2 + (y - py)**2)**2)
            value = np.sum(np.where(hidden, 0, density * kernel)) * step**2
            response[row, col] = value * .8 * np.array([.85, .4, .2])
    return response


def check(tmp, build):
    text = (ROOT / "tests/data/nri_indirect_light_mix.rt").read_text()
    scene = tmp / "scene.rt"
    mix = tmp / "mix"

    def render(name, depth, source=text, layers=None):
        scene.write_text(source)
        output = tmp / (name + ".pfm")
        options = ["--indirect-bounces", depth, "--indirect-samples", 32] if depth else []
        if layers:
            options += ["--light-mix-dir", layers]
        run("hybrid_preview.py", scene, "--build-dir", build, "--output", tmp / "preview.png",
            "--pfm-output", output, *options)
        return read_pfm(output)

    direct = render("direct", 0)
    assert not np.any(direct)
    one = render("one", 1, layers=mix)
    assert np.array_equal(one, read_pfm(mix / "beauty.pfm"))
    manifest = json.loads((mix / "manifest.json").read_text())
    assert (manifest["indirect_samples"], manifest["indirect_bounces"], manifest["max_depth"]) == (32, 1, 2)
    left = reference_layer(144)
    ref = left.mean(axis=(0, 1))
    red = 12 * left[:, :, 0] + 4 * left[:, ::-1, 0]
    rmse = np.sqrt(np.mean((one[:, :, 0] - red)**2))
    print(f"one-bounce red RMSE={rmse:.9g}")
    assert rmse < .015
    for light in manifest["lights"]:
        avg = read_pfm(mix / light["file"]).mean(axis=(0, 1))
        print(f"lamp={light['index']} mean={avg} quadrature={ref} relative_error={np.max(abs(avg/ref-1)):.4g}")
        np.testing.assert_allclose(avg, ref, rtol=.03, atol=0)
    black = render("black", 1, text.replace("0.85 0.4 0.2", "0 0 0"))
    assert not np.any(black)
    # At two added bounces a path returns to the unlit floor. The third can reach the ceiling again.
    deep_mix = tmp / "deep"
    deep = render("deep", 3, layers=deep_mix)
    assert np.min(deep - one) >= -1e-6 and np.mean(deep - one) > .005
    for name, depth, directory, config, rgb in [
        ("identity", 1, mix, {}, "12 0 8"),
        ("mute", 1, mix, {"mute_lights": [0]}, "0 0 0"),
        ("color", 1, mix, {"light_overrides": {"0": [0, 15, 3]}}, "0 15 3"),
        ("deep_color", 3, deep_mix, {"light_overrides": {"0": [0, 15, 3]}}, "0 15 3"),
    ]:
        settings = tmp / "settings.json"
        settings.write_text(json.dumps(config))
        output = tmp / (name + "-mix.pfm")
        run("light_mix_compose.py", directory, output, "--config", settings, "--stream")
        fresh = render(name, depth, text.replace("12 0 8", rgb))
        if name == "identity":
            assert np.array_equal(one, fresh)
        else:
            assert np.mean(np.abs(fresh - read_pfm(directory / "beauty.pfm"))) > .01
        error = np.max(np.abs(fresh - read_pfm(output)))
        print(f"{name} max_abs={error:.9g}")
        assert error < 5e-6
    # A downward-facing lamp adds direct illumination while the other two still bounce.
    mixed_scene = text + "\nmaterial down light 2 8 3\nquad down -0.2 0.8 0.5 0.4 0 0 0 -0.4 0\n"
    mixed_dir = tmp / "mixed"
    mixed = render("mixed", 1, mixed_scene, mixed_dir)
    direct = render("mixed-direct", 0, mixed_scene)
    assert direct.mean() > .01 and np.mean(mixed - direct) > .01
    settings.write_text(json.dumps({"solo_lights": [2]}))
    run("light_mix_compose.py", mixed_dir, tmp / "solo.pfm", "--config", settings)
    # At one bounce the ceiling cannot receive light from this downward emitter.
    np.testing.assert_allclose(read_pfm(tmp / "solo.pfm"), direct, atol=5e-6, rtol=0)
    print("mixed direct and indirect: solo lamp matches direct-only render")

    for options, why in [
        (["--indirect-bounces", 5], "invalid choice"),
        (["--indirect-samples", 8], "requires --indirect-bounces"),
        (["--indirect-bounces", 1, "--indirect-samples", 0], "1..64"),
        (["--indirect-bounces", 1, "--backend", "dxr"], "requires Vulkan"),
    ]:
        run("hybrid_preview.py", scene, *options, error=why)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    with tempfile.TemporaryDirectory() as directory:
        check(Path(directory), parser.parse_args().build_dir.resolve())
