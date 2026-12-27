"""Check area-light sampling against independent surface quadrature and a Light Mix edit."""
import argparse
import json
import tempfile
from pathlib import Path

import numpy as np

from nri_vk_light_mix import ROOT, read_pfm, run


def reference(triangle):
    # Uniform midpoint integration in the light plane, with an analytic occluder test.
    x, y = np.meshgrid((np.arange(256) + .5) / 128 - 1, .6 - (np.arange(128) + .5) * 1.2 / 128)
    inside = (x + 1) / 2 + (.6 - y) / 1.2 < 1 if triangle else np.ones_like(x, bool)
    result = np.empty((32, 64))
    for col in range(64):
        px = (col + .5) / 32 - 1
        visible = inside & (.45 * px + .55 * x < 0)
        for row in range(32):
            py = .5 - (row + .5) / 32
            r2 = 4 + (x - px)**2 + (y - py)**2
            result[row, col] = 5 * .75 * 2.4 * np.mean(visible * 4 / (np.pi * r2**2))
    return result


def check(tmp, build):
    base = (ROOT / "tests/data/nri_area_penumbra.rt").read_text()
    scene = tmp / "test.rt"

    def render(text, samples, *options):
        scene.write_text(text)
        pfm = tmp / "frame.pfm"
        run("hybrid_preview.py", scene, "--build-dir", build, "--output", tmp / "display.png",
            "--pfm-output", pfm, "--area-samples", samples, *options)
        return read_pfm(pfm)

    for shape in ("quad", "triangle"):
        text = base.replace("quad softbox", shape + " softbox")
        ref = reference(shape == "triangle")
        layers = tmp / shape
        old = render(text, 1)
        image = render(text, 64, "--light-mix-dir", layers)
        before, after = [np.sqrt(np.mean((a[:, :, 0] - ref)**2)) for a in (old, image)]
        print(f"{shape} red RMSE: 1={before:.7g}, 64={after:.7g}")
        assert after < min(.03, before * .15)
        assert json.loads((layers / "manifest.json").read_text())["area_samples"] == 64
        np.testing.assert_array_equal(image, read_pfm(layers / "beauty.pfm"))
        edit = tmp / "edit.json"
        edit.write_text(json.dumps({"lights": [[0, 4, 2]]}))
        composed = tmp / (shape + ".pfm")
        run("light_mix_compose.py", layers, composed, "--config", edit)
        fresh = render(text.replace("light 5 0 3", "light 0 4 2"), 64)
        np.testing.assert_allclose(read_pfm(composed), fresh, rtol=0, atol=2e-6)

    for count in [0, 65]:
        run("hybrid_preview.py", scene, "--area-samples", count, error="1..64")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), parser.parse_args().build_dir.resolve())
