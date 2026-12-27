"""Vulkan Light Mix transport checks with analytic rays and independently rendered edits."""
import argparse
import json
import tempfile
from pathlib import Path

import numpy as np

from nri_vk_light_mix import ROOT, read_pfm, run


def check(tmp, build):
    def render(name, text, *flags, save=True):
        scene = tmp / (name + ".rt")
        scene.write_text(text)
        layers = tmp / name
        image = tmp / (name + ".pfm")
        run("hybrid_preview.py", scene, "--build-dir", build, "--output", tmp / "display.png",
            "--pfm-output", image, *flags, *(["--light-mix-dir", layers] if save else []))
        result = read_pfm(image)
        if save:
            np.testing.assert_array_equal(result, read_pfm(layers / "beauty.pfm"))
        return result

    def compare(name, settings, reference):
        config = tmp / "mix.json"
        config.write_text(json.dumps(settings))
        output = tmp / (name + "-composed.pfm")
        run("light_mix_compose.py", tmp / name, output, "--config", config, "--stream")
        delta = np.max(np.abs(read_pfm(output) - reference))
        print(f"{name} recompose max_abs={delta:.9g}")
        assert delta < 1e-5

    edit = {"light_overrides": {"0": [0, 6, 2]}, "environment": [2, 0, .5]}
    for name in ("mirror", "glass"):
        text = (ROOT / f"tests/data/nri_{name}_env.rt").read_text()
        flags = [] if name == "mirror" else ["--indirect-bounces", 2, "--indirect-samples", 64]
        beauty = render(name, text, *flags)
        changed = text.replace("10 0 4", "0 6 2").replace("env 0.2 0.4 0.8", "env 0.4 0 0.4")
        fresh = render(name + "-edit", changed, *flags, save=False)
        assert np.max(abs(beauty - fresh)) > 1
        compare(name, edit, fresh)
        response = read_pfm(tmp / name / "light_0000.pfm")
        environment = read_pfm(tmp / name / "environment.pfm")
        if name == "mirror":
            np.testing.assert_allclose(response[12, 16], [.8, .6, .4], atol=1e-6)
            np.testing.assert_allclose(environment[0, 0], [.16, .24, .32], atol=1e-6)
            assert not np.any(environment[12, 16]) and not np.any(response[0, 0])
        else:
            # 30 degrees in air. Only the refracted center ray intersects the narrow lamp
            # at x=2*tan(30)+tan(asin(1/3)). Straight transmission would miss.
            ci, ct = np.sqrt(.75), np.sqrt(8/9)
            f = .5 * (((ci - 1.5*ct)/(ci + 1.5*ct))**2 + ((1.5*ci - ct)/(1.5*ci + ct))**2)
            transmission = response[12, 16] * 1.5**2
            reflection = environment[12, 16] / [.2, .4, .8]
            np.testing.assert_allclose(transmission + reflection, 1, atol=2e-6)
            np.testing.assert_allclose(reflection, f, atol=2e-6)
            low = render("two-paths", text, "--indirect-bounces", 1, "--indirect-samples", 2)
            np.testing.assert_allclose(low, beauty, atol=1e-5, rtol=0)
            print(f"glass Fresnel={f:.7g} sampled={reflection[0]:.7g}")

    # A thin slab has opposing normals. The two transmission eta factors cancel.
    slab = """size 17 17
camera 0 0 2 0 0 0 0 1 0 10
material clear glass 1 1 1 1.5
material lamp light 1 2 3
quad clear -2 -2 0 4 0 0 0 4 0
quad clear -2 2 -0.2 4 0 0 0 -4 0
quad lamp -2 -2 -1 4 0 0 0 4 0
"""
    slab_result = render("slab", slab, "--indirect-bounces", 2, "--indirect-samples", 64)
    # Two transmissions only at this path length, near normal incidence.
    slab_mean = slab_result.mean(axis=(0, 1)) / [1, 2, 3]
    np.testing.assert_allclose(slab_mean, .96**2, atol=.01)
    print(f"glass slab transmission={slab_mean[0]:.7g}")

    # A camera-visible diffuse receiver can see these upward lamps only via the mirror.
    indirect = (ROOT / "tests/data/nri_indirect_light_mix.rt").read_text()
    indirect = indirect.replace("bounce diffuse", "bounce mirror")
    flags = ["--indirect-bounces", 2, "--indirect-samples", 32]
    bounced = render("bounce", indirect, *flags)
    assert bounced.mean() > .005
    changed = indirect.replace("12 0 8", "0 7 1")
    compare("bounce", {"light_overrides": {"0": [0, 7, 1]}},
            render("bounce-edit", changed, *flags, save=False))

    # Outward normal points away from the camera. 60 degrees exceeds asin(1/1.5).
    tir = """size 17 17
camera 0 0 2 1.7320508 0 1 0 1 0 12
material clear glass 1 1 1 1.5
material lamp light 1 2 3
quad clear -8 8 0 16 0 0 0 -16 0
quad lamp 7 0.5 3 3 0 0 0 -1 0
env 9 9 9
"""
    total = render("tir", tir)
    np.testing.assert_allclose(total[8, 8], [1, 2, 3], atol=1e-6)
    assert not np.any(read_pfm(tmp / "tir/environment.pfm")[8, 8])

    base = """size 17 17
camera 0 0 2 0 0 0 0 1 0 35
material floor diffuse 0.5 0.25 0.75
quad floor -3 -3 0 6 0 0 0 6 0
"""
    uniform = render("uniform", base + "env 2 4 8\n")
    np.testing.assert_allclose(uniform, np.broadcast_to([1, 1, 6], uniform.shape), atol=1e-6)
    compare("uniform", {"environment": [.25, 2, 0]}, uniform * [.25, 2, 0])
    # Four longitude texels, two latitude rows. Vertical gradient catches flipped PFM rows.
    texels = np.arange(24, dtype="<f4").reshape(2, 4, 3) / 8
    (tmp / "sky.pfm").write_bytes(b"PF\n4 2\n-1.0\n" + texels[::-1].tobytes())
    sky = base.replace("diffuse 0.5 0.25 0.75", "mirror 1 1 1") + "envmap sky.pfm 2\n"
    hdr = render("hdr", sky)
    np.testing.assert_allclose(hdr[8, 8], texels[:, 2:4].mean((0, 1))*2, atol=1e-4)
    assert hdr[0, 8, 0] < hdr[-1, 8, 0]
    compare("hdr", {"environment": [.5, .5, .5]}, render("half", sky.replace("pfm 2", "pfm 1"), save=False))
    # Point along -X, through empty pixels, on the horizontal seam.
    background = sky.replace("0 0 2 0 0 0", "0 0 2 -1 0 2")
    miss = render("background", background)
    np.testing.assert_allclose(miss[8, 8], texels[:, [0, 3]].mean((0, 1))*2, atol=1e-4)
    print("TIR, diffuse environment, HDR reflection and background seam passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), parser.parse_args().build_dir.resolve())
