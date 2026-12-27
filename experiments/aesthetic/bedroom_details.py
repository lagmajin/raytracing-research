"""Emit matched 1:1 crops of the Bedroom experiment's linear images."""
import json
from pathlib import Path
import argparse

import numpy as np
from PIL import Image

from bedroom_effects import display, read_pfm


def comparison(folder):
    settings = json.loads((folder/"settings.json").read_text())
    frames = [read_pfm(folder/name) for name in ("original.pfm", "final.pfm")]
    if frames[0].shape != frames[1].shape:
        raise ValueError("expected matching image dimensions")
    h, w = frames[0].shape[:2]
    rows = []
    # The same film coordinates in each column, without resizing or auto exposure.
    for x, y in ((.06, .37), (.64, .69)):
        i, j = int(y*h), int(x*w)
        crops = [display(f[i:i+h//4, j:j+w//4], tone_map=settings["order"][-1]) for f in frames]
        rows.append(np.concatenate(crops, axis=1))
    Image.fromarray(np.concatenate(rows, axis=0)).save(folder/"details.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    comparison(parser.parse_args().folder)
