"""Compare equal-disk pupil overlap against rendered constant radiance."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
from bedroom_effects import read_pfm


def measure(renderer, folder):
    scene = folder/"uniform.rt"
    scene.write_text("""size 512 256
camera 0 0 0 0 0 -1 0 1 0 90
focus 2
aperture .12
lens-effects 1 0
material panel light 1 1 1
quad panel -10 -10 -4 20 0 0 0 20 0
""")
    y, x = np.mgrid[:256, :512]
    distance = np.hypot(x-255.5, y-127.5)/256
    reference = (2*np.arccos(distance/2)-.5*distance*np.sqrt(4-distance**2))/np.pi
    errors = []
    for mode in ([], ["--pupil-interval"]):
        frame = folder/"uniform.pfm"
        subprocess.run([renderer, scene, frame, "32", "42", "2", "--resident", "9", *mode], check=True)
        samples = json.loads(frame.with_suffix(".pfm.json").read_text())["resident_ms"]
        rgb = read_pfm(frame)
        diff = rgb[..., 0]-reference
        errors.append(np.sqrt(np.mean(diff**2)))
        print(mode, "mean", rgb.mean(), "bias", diff.mean(), "RMSE", errors[-1],
              "median ms", np.median(samples))
        assert abs(diff.mean()) < .002
    assert errors[1] < errors[0]


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        measure(sys.argv[1], Path(folder))
