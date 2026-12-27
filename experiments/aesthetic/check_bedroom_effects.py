"""Render isolated controls against one unchanged Bedroom frame."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import numpy as np

from bedroom_effects import EFFECTS, SCENE, capture, read_pfm, variant


def test_controls(scene, renderer, folder):
    def render(source, name):
        pfm = folder/(name+".pfm")
        subprocess.run([renderer, source, pfm, "2", "42", "8"], check=True, stdout=subprocess.DEVNULL)
        return read_pfm(pfm)

    raw = render(scene, "original")
    off = dict.fromkeys(EFFECTS, 0)
    np.testing.assert_array_equal(capture(raw, off, 42), raw)
    for key in EFFECTS:
        levels = {**off, key: 1}
        if key in SCENE:
            directory = folder/key
            directory.mkdir()
            source = variant(scene, directory, levels, 42)
            image = render(source, key)
        else:
            image = capture(raw, levels, 42)
            np.testing.assert_array_equal(image, capture(raw, levels, 42))
        assert np.isfinite(image).all()
        count = np.count_nonzero(np.any(image != raw, axis=2))
        print(key, count)
        assert count, key


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scene", type=Path)
    p.add_argument("renderer", type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scene.resolve().parent) as tmp:
        test_controls(args.scene.resolve(), args.renderer.resolve(), Path(tmp))
