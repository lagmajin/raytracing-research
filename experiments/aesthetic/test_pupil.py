"""Render an out-of-focus light to check disk versus regular hexagon support."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image
from bedroom_effects import read_pfm


def check(renderer, folder):
    images = []
    for blades in (0, 6):
        scene = folder / "point.rt"
        scene.write_text(f"""size 96 96
camera 0 0 0 0 0 -1 0 1 0 60
focus 1
aperture 0.48
aperture-blades {blades}
material lamp light 1 1 1
quad lamp -.14 -.14 -4 .28 0 0 0 .28 0
""")
        image = folder / "point.pfm"
        subprocess.run([renderer, scene, image, "512", "42", "2"], check=True)
        a = read_pfm(image)[..., 0]
        assert np.isfinite(a).all() and a.sum() > 0
        y, x = np.indices(a.shape) - 47.5
        assert abs((x*a).sum()/a.sum()) < .6 and abs((y*a).sum()/a.sum()) < .6
        images.append(a)
    disk, hexagon = images
    assert disk[:, 76:].sum() > 0 and hexagon[:, 77:].sum() == 0
    assert hexagon[77:].sum() > 0
    assert abs(disk.sum()/hexagon.sum()-1) < .08
    return Image.fromarray(np.clip(np.hstack(images)*13000, 0, 255).astype(np.uint8))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        for renderer in sys.argv[1:]:
            check(renderer, Path(folder)).save(Path(folder) / "pupil.png")
