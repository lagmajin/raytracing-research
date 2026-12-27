"""Allocate a fixed mean of two indirect slots from independent pilot PFMs."""
import argparse
from pathlib import Path

import numpy as np

from bedroom_effects import read_pfm


def allocate(full, reduced):
    if full.shape != reduced.shape or full.ndim != 3 or full.shape[2] != 3:
        raise ValueError("expected matching RGB pilots")
    error = np.mean((full.astype(np.float64)-reduced)**2, axis=2)
    if not error.size or not np.isfinite(error).all():
        raise ValueError("invalid pilot")
    h, w = error.shape
    # Extend partial tiles so the statistic is per pixel, including at the bottom.
    padded = np.pad(error, ((0, -h % 16), (0, -w % 16)), mode="edge")
    mse = padded.reshape((h+15)//16, 16, (w+15)//16, 16).mean((1, 3))
    return distribute(mse)


def single_pilot(image):
    """Estimate contrast from 4x4 block means within each 16x16 tile."""
    if image.ndim != 3 or image.shape[2] != 3 or not image.size or not np.isfinite(image).all():
        raise ValueError("expected finite RGB pilot")
    y = np.maximum(image @ np.array([.2126, .7152, .0722]), 0.)
    h, w = y.shape
    padded = np.pad(y, ((0, -h % 16), (0, -w % 16)), mode="edge")
    blocks = padded.reshape((h+15)//16, 4, 4, (w+15)//16, 4, 4).mean((2, 5))
    mean = blocks.mean((1, 3))
    # Normalize to scene scale. Limit the influence of bright emitters
    # where primary emission is unaffected by indirect thinning.
    scale = np.median(mean[mean > 0]) if mean.any() else 1.
    contrast = blocks.std((1, 3)) / (mean + .15*scale)
    score = np.minimum(mean/scale, 3.) + 12*np.minimum(contrast, .8)**2
    return distribute(score)


def distribute(mse):
    # Approximate error by mse/k. The marginal decrease for slot k+1
    # is mse/(k*(k+1)). Prefer lower k on ties, including all-black pilots.
    gains = mse[None, :, :]/np.array([2, 6, 12])[:, None, None]
    chosen = np.argsort(-gains.ravel(), kind="stable")[:mse.size]
    counts = np.bincount(chosen % mse.size, minlength=mse.size)
    return (1+counts).astype(np.uint8).reshape(mse.shape)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("full", type=Path)
    parser.add_argument("reduced", type=Path, nargs="?", help="omit to use contrast from a single pilot")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    first = read_pfm(args.full)
    tiles = allocate(first, read_pfm(args.reduced)) if args.reduced else single_pilot(first)
    with args.output.open("xb") as f:
        f.write(tiles.tobytes())
    print("tiles per slot count", np.bincount(tiles.ravel()).tolist())
