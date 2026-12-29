"""Compare same-view studio A/B files or sum a dedicated RT_STUDIO_RAYS output."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from auto_lod import read_pfm


def load(path):
    if path.suffix.lower() == ".pfm":
        image = read_pfm(path)
    else:
        with Image.open(path) as src:
            image = np.asarray(src.convert("RGB"))
    if not np.isfinite(image).all():
        raise ValueError(f"nonfinite image {path}")
    return image.astype(np.float64)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--reference", type=Path)
    modes.add_argument("--rays", action="store_true")
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args()
    if args.reference:
        ref = load(args.reference)
    for path in args.images:
        image = load(path)
        row = {"file": str(path)}
        if args.rays:
            if path.suffix.lower() != ".pfm" or (image < 0).any() or (image != np.floor(image)).any():
                raise ValueError("expected ray counts in linear PFM")
            row.update(zip(("primary", "continuation_and_sss", "shadow"),
                           image.sum(axis=(0, 1), dtype=np.uint64).tolist()))
        else:
            if ref.shape != image.shape or path.suffix.lower() != args.reference.suffix.lower():
                raise ValueError("resolution or format mismatch")
            delta = image - ref
            row.update(mae=float(np.abs(delta).mean()), rmse=float(np.sqrt((delta**2).mean())),
                       p99=float(np.percentile(np.abs(delta), 99)))
        print(json.dumps(row))


if __name__ == "__main__":
    main()
