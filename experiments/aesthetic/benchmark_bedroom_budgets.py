"""Reproduce paired Bedroom dispatch timing and check spatial sampling errors.

Pass the walk variant.rt. The full reference has the same primary sample
count, not a converged ground truth. Cache each first result for replay.
"""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np

from bedroom_effects import read_pfm


def compare(reference, sample):
    if not np.isfinite(reference).all() or not np.isfinite(sample).all() or reference.shape != sample.shape:
        raise ValueError("invalid image or mismatched dimensions")
    diff = sample-reference
    y = diff @ np.array([.2126, .7152, .0722])
    h, w = np.array(y.shape)//16
    if min(h, w) < 2:
        raise ValueError("expected at least two tiles per dimension")
    means = y[:16*h, :16*w].reshape(h, 16, w, 16).mean((1, 3))
    seam, interior = [], []
    for axis in range(2):
        gradient = np.abs(np.diff(y, axis=axis)).swapaxes(0, axis)
        edges = np.arange(1, y.shape[axis]) % 16 == 0
        seam.append(gradient[edges].mean())
        interior.append(gradient[~edges].mean())
    bright = reference.mean(axis=2) >= 1
    squared = np.mean(diff**2, axis=2)
    return dict(bright_fraction=float(bright.mean()),
                bright_mse_share=float(squared[bright].sum()/squared.sum()) if squared.sum() else None,
                bright_rmse=float(np.sqrt(squared[bright].mean())) if bright.any() else None,
                other_rmse=float(np.sqrt(squared[~bright].mean())) if not bright.all() else None,
                rgb_mean_delta=float(diff.mean()), rgb_rmse=float(np.sqrt((diff*diff).mean())),
                tile_mean_rms=float(np.sqrt((means*means).mean())),
                boundary_mae=float(np.mean(seam)), interior_mae=float(np.mean(interior)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("renderer", type=Path)
    parser.add_argument("scene", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--albedo", action="store_true", help="compare quarter and albedo budgets with full shadows")
    parser.add_argument("--albedo-passes", type=int, default=12, choices=range(2, 13))
    parser.add_argument("--indirect-tiles", type=Path)
    parser.add_argument("--reference", type=Path, help="external linear reference PFM")
    parser.add_argument("--guided-passes", type=int, default=12, choices=range(2, 13))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.guided_passes != 12 and not args.indirect_tiles:
        parser.error("--guided-passes requires --indirect-tiles")
    if args.indirect_tiles and args.albedo:
        parser.error("choose one budget experiment")
    if args.albedo_passes != 12 and not args.albedo:
        parser.error("--albedo-passes requires --albedo")
    args.output.mkdir(parents=True)
    settings = [(n, mode) for n in ("half", "quarter") for mode in ("all", "iid", "tile")]

    if args.albedo:
        settings = [("quarter", "all"), ("albedo", "all")]

    if args.indirect_tiles:
        settings = [("quarter", "all"), ("guided", "all")]

    def render(name, options, passes=12):
        path = args.output/(name+".pfm")
        subprocess.run([args.renderer, args.scene, path, "32", str(args.seed), "8", "--batch-passes",
                        str(passes), "--compact-mesh", *options], check=True, stdout=subprocess.DEVNULL)
        meta = json.loads(path.with_suffix(".pfm.json").read_text())
        if meta["batch_passes"] != passes or not meta["compact_mesh"]:
            raise ValueError("unexpected render configuration")
        return read_pfm(path), meta

    reference = read_pfm(args.reference) if args.reference else render("reference", [])[0]
    records = []
    for i, (fraction, shadow) in enumerate(settings+settings[::-1]):
        name = fraction+"-"+shadow
        flag = "--albedo-budget" if fraction == "albedo" else "--"+fraction+"-indirect"
        options = ["--rr-depth", "3", flag, "--coherent-pairs"]
        if fraction == "guided":
            options = ["--rr-depth", "3", "--indirect-tiles", args.indirect_tiles, "--coherent-pairs"]
        if shadow != "all":
            options.append("--cost-shadow")
        if shadow == "tile":
            options.append("--shadow-tiles")
        repeat = i >= len(settings)
        passes = args.albedo_passes if fraction == "albedo" else 12
        if fraction == "guided":
            passes = args.guided_passes
        sample, meta = render(name+("-repeat" if repeat else ""), options, passes)
        if args.indirect_tiles and meta["indirect_tiles"] != (fraction == "guided"):
            raise ValueError("unexpected tile budget")
        if args.albedo and meta["albedo_budget"] != (fraction == "albedo"):
            raise ValueError("unexpected indirect budget")
        if repeat:
            np.testing.assert_array_equal(sample, read_pfm(args.output/(name+".pfm")))
        row = dict(mode=name, seed=args.seed, reference=str(args.reference or "internal"), passes=passes, dispatch_ms=meta["gpu_dispatch_ms"],
                   last_shadow=meta["shadow_rays"], last_bounce=meta["bounce_rays"],
                   **compare(reference, sample))
        if (args.albedo or args.indirect_tiles) and reference.shape == (1080, 1920, 3):
            # Fixed image-space probes for the Bedroom camera, not visibility labels.
            for region, y in (("shade", 967), ("edge", 994), ("lit", 1008)):
                roi = np.s_[y:y+14, 1550:1630]
                row[region+"_rmse"] = float(np.sqrt(np.mean((sample[roi]-reference[roi])**2)))
        records.append(row)
        print(json.dumps(row), flush=True)
    (args.output/"report.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
