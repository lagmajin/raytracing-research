"""Check --lobes captures of scenes/transport_lobes.rt, including routing."""
from pathlib import Path
import argparse
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from transport_aov import LOBES, read_pfm


def check(folder):
    # Panel bounds allow for camera jitter and the Vulkan pixel-center raster.
    bounds = {"specular": (7, 25), "reflection": (7, 57), "refraction": (38, 57),
              "sss": (54, 72), "coat": (69, 88)}
    beauty = read_pfm(folder / "beauty.pfm")
    assert beauty.shape == (64, 96, 3)
    total = np.zeros_like(beauty)
    for name in LOBES:
        layer = read_pfm(folder / (name + ".pfm"))
        assert layer.shape == beauty.shape
        assert layer.min() >= 0 and layer.max() > 0, (folder, name)
        if name in bounds:
            left, right = bounds[name]
            x = np.flatnonzero(layer.sum(axis=(0, 2)))
            assert left <= x.min() and x.max() < right, (name, x)
        total += layer
    np.testing.assert_allclose(total, beauty, atol=2e-6, rtol=2e-5)
    print(folder, "OK", np.max(np.abs(total - beauty)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    for directory in parser.parse_args().folders:
        check(directory)
