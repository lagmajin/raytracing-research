"""Image and transport checks for the optional Vulkan quality controls."""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from nri_vk_light_mix import ROOT, read_pfm, run
from nri_vk_area_sampling import reference


def write_map(path, data):
    h, w = data.shape[:2]
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode() + data[::-1].astype("<f4").tobytes())


def check(tmp, build, test_aces):
    def render(name, text, *flags):
        scene = tmp / f"{name}.rt"
        scene.write_text(text)
        output = tmp / f"{name}.pfm"
        proc = subprocess.run([sys.executable, str(ROOT / "tools/hybrid_preview.py"), str(scene),
                               "--build-dir", str(build), "--pfm-output", str(output),
                               "--output", str(tmp / f"{name}.png"), *map(str, flags)],
                              cwd=ROOT, capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stdout + proc.stderr)
        return read_pfm(output), proc.stdout

    panel = (ROOT / "tests/data/nri_ggx_panel.rt").read_text()
    image, _ = render("ggx", panel)
    np.testing.assert_allclose(image[24, 32], np.array([8, 4.4, 1.2])*1.44*4/(9*np.pi), atol=1e-6)
    for kind in ("ggxms", "ggxauto"):
        compensated, _ = render(kind, panel.replace(" ggx ", f" {kind} "))
        assert compensated.mean() > image.mean()
    ref, _ = render("ggx-ref", panel, "--area-samples", 64)
    mix = tmp / "mix"
    mis, _ = render("mis", panel, "--mis", "--area-samples", 32, "--indirect-bounces", 1,
                    "--indirect-samples", 32, "--light-mix-dir", mix)
    run("light_mix_compose.py", mix, tmp / "mixed.pfm")
    np.testing.assert_allclose(mis, read_pfm(tmp / "mixed.pfm"), atol=5e-6)
    print("GGX MIS mean ratio", mis.mean()/ref.mean())
    assert abs(mis.mean()/ref.mean()-1) < .02

    plane = """size 64 48
camera 0 0 2 0 0 0 0 1 0 50
material floor diffuse 1 1 1
quad floor -4 -4 0 8 0 0 0 8 0
envmap bright.pfm
"""
    sky = np.full((32, 64, 3), .01)
    sky[15:17, 47:49] = 32
    write_map(tmp / "bright.pfm", sky)
    # The four bright bilinear basis functions are symmetric around +Z.
    # Integrate sin(phi) sin(theta)^2 times the tent-filtered excess radiance.
    q = np.linspace(-2, 2, 8192, endpoint=False) + 2/8192
    tent = np.clip(1.5 - np.abs(q), 0, 1)
    angle = q*np.pi/32
    expected = .01 + (32-.01)*np.mean(tent*np.cos(angle))*np.mean(tent*np.cos(angle)**2)*(np.pi/8)**2/np.pi
    flags = ["--indirect-bounces", 1, "--indirect-samples", 32]
    base, _ = render("bsdf", plane, *flags)
    env, _ = render("importance", plane, *flags, "--env-importance")
    print("HDR expected, mean, RMSE bsdf, mixture", expected, env.mean(),
          np.mean((base-expected)**2)**.5, np.mean((env-expected)**2)**.5)
    assert abs(env.mean()/expected-1) < .04
    assert np.mean((env-expected)**2) < np.mean((base-expected)**2)

    penumbra = (ROOT / "tests/data/nri_area_penumbra.rt").read_text()
    fixed, _ = render("fixed", penumbra, "--area-samples", 32)
    adaptive, log = render("adaptive", penumbra, "--adaptive-area")
    used, total = map(int, re.search(r"pilot_inclusive_samples=(\d+) fixed_samples=(\d+)", log).groups())
    assert 0 < used < total == 32*64*32
    target = reference(False)
    mapped = target / (1 + target)
    srgb = np.where(mapped <= .0031308, 12.92*mapped, 1.055*mapped**(1/2.4)-.055)
    display_ref = np.rint(255*srgb)
    variants = [("fixed", fixed), ("adaptive", adaptive)]
    for floor in (16, 24):
        label = f"floor-{floor}"
        result, log = render(label, penumbra, "--adaptive-area", "--area-floor", floor)
        count = int(re.search(r"pilot_inclusive_samples=(\d+)", log).group(1))
        assert count == total - (total-used)//20*(28-floor)
        variants.append((label, result))
        print(label, "pilot inclusive", count)
    for label, result in variants:
        error = abs(result[:, :, 0] - target)
        print(label, "mean center p99", error.mean(), error[8:24, 16:48].mean(), np.percentile(error, 99))
        with Image.open(tmp / f"{label}.png") as png:
            display_error = abs(np.asarray(png)[:, :, 0] - display_ref)
        print(label, "PNG red mean center p99", display_error.mean(),
              display_error[8:24, 16:48].mean(), np.percentile(display_error, 99))
        assert display_error.mean() < 6
        assert error.mean() < .025 and np.percentile(error, 99) < .1
    print("adaptive area pilot inclusive", used, total)
    tir = """size 17 17
camera 0 0 2 1.7320508 0 1 0 1 0 12
material clear glass 1 1 1 1.5
quad clear -8 8 0 16 0 0 0 -16 0
env 1 1 1
"""
    render("tir", tir, "--glass-events", tmp / "events.pfm")
    np.testing.assert_allclose(read_pfm(tmp / "events.pfm")[8, 8], [1, 0, 1])
    print("TIR paths identified")

    from nri_vk_indirect_light_mix import reference_layer
    tiles = (ROOT / "tests/data/nri_translated_quads.rt").read_text()
    high, _ = render("high", tiles.replace("128 80", "256 160"))
    layers = tmp / "ssaa-mix"
    low, log = render("low", tiles, "--ssaa", 2, "--light-mix-dir", layers)
    np.testing.assert_allclose(low, high.reshape(80, 2, 128, 2, 3).mean((1, 3)), atol=2e-6)
    assert json.loads((layers / "manifest.json").read_text())["spp"] == 4
    run("light_mix_compose.py", layers, tmp / "resolved.pfm")
    np.testing.assert_allclose(read_pfm(tmp / "resolved.pfm"), low, atol=2e-6)
    assert "gbuffer_readback_bytes=0" in log

    checker = np.indices((64, 64)).sum(axis=0) % 2
    write_map(tmp / "checker.pfm", np.repeat(checker[..., None], 3, axis=2))
    textured = plane.replace("envmap bright.pfm", """albedo-map floor checker.pfm
uv-transform floor 30 30 0.1 0.2
env 1 1 1""")
    point, _ = render("point", textured)
    mip, _ = render("mip", textured, "--mipmaps")
    print("checker mean/std", point.mean(), point.std(), mip.mean(), mip.std())
    assert point.std() > .05 and mip.std() < .01 and abs(mip.mean()-.5) < .01

    plain, _ = render("plain", tiles)
    shared, log = render("shared", tiles, "--instance-triangles", 2)
    assert "built_triangles=6 scene_triangles=10" in log
    np.testing.assert_array_equal(shared, plain)
    grid = tiles.split("quad red")[0] + "".join(
        f"quad red {i+x/8-4} {y/8} 0 0.125 0 0 0 0.125 0\n"
        for i in range(8) for x in range(8) for y in range(8)) + tiles[tiles.index("quad lamp"):]
    full, a = render("grid", grid)
    shared, b = render("instances", grid, "--instance-triangles", 128)
    np.testing.assert_array_equal(full, shared)
    print("AS bytes", *(re.search(r"as_storage_bytes=(\d+)", s).group(1) for s in (a,b)))
    assert "built_triangles=130 scene_triangles=1026" in b

    room = (ROOT / "tests/data/nri_indirect_light_mix.rt").read_text()
    filtered = tmp / "filtered.pfm"
    raw, log = render("room", room, "--indirect-bounces", 1, "--indirect-samples", 4,
                      "--denoised-pfm", filtered)
    assert f"gbuffer_readback_bytes={raw.size*8}" in log
    left = reference_layer(144)[:, :, 0]
    target = 12*left + 4*left[:, ::-1]
    errors = [np.mean((im[:, :, 0]-target)**2)**.5 for im in (raw, read_pfm(filtered))]
    print("guided red RMSE", *errors)
    assert errors[1] < errors[0]
    if test_aces:
        for level, expected_code in ((.18, 89), (1, 180), (10, 244)):
            name = f"patch-{level}"
            patch, _ = render(name, plane.replace("envmap bright.pfm", f"env {level} {level} {level}"),
                              "--tone-map", "aces")
            np.testing.assert_allclose(patch, level, atol=1e-5)
            np.testing.assert_allclose(np.asarray(Image.open(tmp / f"{name}.png")), expected_code, atol=1)



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--aces", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), args.build_dir.resolve(), args.aces)
