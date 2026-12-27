"""Analytic fiber return, white furnace and shared directional window map."""
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from bedroom_effects import read_pfm, save_pfm
from bedroom_loft import landscape


def check(renderer, folder):
    scene, image = folder/"probe.rt", folder/"probe.pfm"
    camera = "size 48 32\ncamera 0 0 3 0 0 0 0 1 0 12\n"

    def render(text):
        scene.write_text(camera+text)
        subprocess.run([renderer, scene, image, "256", "42", "3"], check=True)
        pixels = read_pfm(image)
        assert np.isfinite(pixels).all() and pixels.min() >= 0
        return pixels

    white = render("""env 1 1 1
material bed fabric 1 1 1 .65
surface-detail bed fiber
quad bed -5 -5 0 10 0 0 0 10 0
""")
    # The bed has a small procedural albedo modulation in [.97,1].
    print(renderer, "furnace", white.mean())
    assert .95 < white.mean() < 1.01
    field = np.full((64, 128, 3), .1, np.float32)
    field[23:41, 54:74] = [.25, .5, .75]
    save_pfm(folder/"sky.pfm", field)
    panel = render("""material a light 2 2 2
material b light 1 1 1
albedo-map a sky.pfm
albedo-map b sky.pfm
surface-detail a panorama
surface-detail b panorama
quad a -2 -2 0 2 0 0 0 4 0
quad b 0 -2 0 2 0 0 0 4 0
""")
    np.testing.assert_allclose(panel[:, :20].mean((0, 1)), [.5, 1, 1.5], atol=.001)
    np.testing.assert_allclose(panel[:, -20:].mean((0, 1)), [.25, .5, .75], atol=.001)


if __name__ == "__main__":
    sky = landscape(42, 256)
    np.testing.assert_array_equal(sky, landscape(42, 256))
    assert sky.min() >= 0 and sky.max() <= 1 and sky.std() > .1
    with tempfile.TemporaryDirectory() as tmp:
        for renderer in sys.argv[1:]:
            check(renderer, Path(tmp))
