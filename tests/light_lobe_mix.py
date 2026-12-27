"""Verify two independently animated source/lobe cells and additive closure."""
from pathlib import Path
import argparse
import json
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from light_mix_compose import compose_lobes
from pfm import read_pfm


def check(folder):
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["sources"] == ["environment", "remainder", "light0", "light1"]
    base = compose_lobes(folder, manifest, None, {}, 0)
    np.testing.assert_allclose(base, read_pfm(folder / "beauty.pfm"), atol=2e-6, rtol=2e-5)
    diffuse = read_pfm(folder / "light0.diffuse.pfm")
    reflection = read_pfm(folder / "light1.reflection.pfm")
    assert diffuse.max() > 0 and reflection.max() > 0
    overrides = {
        "diffuse": {"keyframes": [{"time": 0}, {"time": 2, "mute_lights": [0]}]},
        "reflection": {"light_overrides": {"1": [2, 1, 0]}},
    }
    actual = compose_lobes(folder, manifest, None, overrides, 1)
    expected = base - .5 * diffuse + reflection * [1, 0, -1]
    np.testing.assert_allclose(actual, expected, atol=1e-12)
    print(folder, "OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    for directory in parser.parse_args().folders:
        check(directory)
