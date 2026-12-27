"""Off-axis stop and linear HDR optics probes. Pass the CPU and/or DXR executable."""
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm
from bedroom_refined import diffraction_kernel, ghosts, finish


def check():
    kernel = diffraction_kernel(6)
    np.testing.assert_allclose(kernel.sum(), 1, atol=1e-6)
    np.testing.assert_allclose(kernel, kernel[::-1, ::-1], atol=1e-7)
    y, x = np.mgrid[-96:97, -96:97]
    ring = (np.hypot(y, x) > 20) & (np.hypot(y, x) < 54)
    axis = np.cos(6*np.arctan2(y, x))
    assert kernel[ring & (axis > .9)].sum() > 5*kernel[ring & (axis < -.9)].sum()
    rgb = np.zeros((256, 512, 3), np.float32)
    rgb[121:135, 391:405] = 20
    reflected = ghosts(rgb, 6)
    assert reflected.min() >= 0 and reflected.max() > 0
    assert reflected[:, 256:].max() < 1e-7
    np.testing.assert_array_equal(finish(rgb, dict(optics=0, sensor=0), 42), rgb)


def probe(renderer, folder, spp=256):
    results = []
    for shift, spherical in ((0, 0), (.95, 0), (.95, .18)):
        scene = folder/"source.rt"
        scene.write_text(f"""size 240 96
camera 0 0 0 0 0 -1 0 1 0 90
focus 1
aperture .28
lens-effects {shift} {spherical}
material lamp light 1 1 1
quad lamp 2.3 -.1 -4 .2 0 0 0 .2 0
""")
        frame = folder/"point.pfm"
        subprocess.run([renderer, scene, frame, str(spp), "42", "2"], check=True)
        results.append(read_pfm(frame)[:, 144:, 0])
    disk, clipped, spherical = results
    ratio = clipped.sum()/disk.sum()
    print("off-axis relative energy", ratio)
    assert .42 < ratio < .85
    assert np.abs(spherical-clipped).sum() > .08*clipped.sum()
    return np.hstack(results)


if __name__ == "__main__":
    check()
    with tempfile.TemporaryDirectory() as folder:
        for renderer in sys.argv[1:]:
            probe(renderer, Path(folder))
