"""Reproduce paired Bedroom dispatch timing and check spatial sampling errors.

Pass the walk variant.rt. The full reference has the same primary sample
count, not a converged ground truth. Cache each first result for replay.
"""
import argparse
import json
from pathlib import Path
import subprocess
import time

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
    parser.add_argument("--shadow-sweep", action="store_true",
                        help="compare full shadows and cost thresholds 0.05, 0.2, 0.8 at fixed quarter budget")
    parser.add_argument("--albedo", action="store_true", help="compare quarter and albedo budgets with full shadows")
    parser.add_argument("--albedo-passes", type=int, default=12, choices=range(2, 13))
    parser.add_argument("--indirect-tiles", type=Path)
    parser.add_argument("--compare-sums", action="store_true", help="verify CPU/GPU FP64 parity at fixed quarter budget")
    parser.add_argument("--gpu-tiles", action="store_true")
    parser.add_argument("--reference", type=Path, help="external linear reference PFM")
    parser.add_argument("--guided-passes", type=int, default=12, choices=range(2, 13))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    guided = args.indirect_tiles or args.gpu_tiles
    if args.shadow_sweep and (guided or args.albedo or args.compare_sums):
        parser.error("--shadow-sweep uses a fixed quarter budget")
    if args.compare_sums and (guided or args.albedo):
        parser.error("--compare-sums uses a fixed quarter budget")
    if args.gpu_tiles and args.indirect_tiles:
        parser.error("choose GPU or file tiles")
    if args.guided_passes != 12 and not guided:
        parser.error("--guided-passes requires --indirect-tiles or --gpu-tiles")
    if guided and args.albedo:
        parser.error("choose one budget experiment")
    if args.albedo_passes != 12 and not args.albedo:
        parser.error("--albedo-passes requires --albedo")
    args.output.mkdir(parents=True)
    settings = [(n, mode) for n in ("half", "quarter") for mode in ("all", "iid", "tile")]

    if args.albedo:
        settings = [("quarter", "all"), ("albedo", "all")]

    if guided:
        settings = [("quarter", "all"), ("guided", "all")]

    if args.compare_sums:
        settings = [("quarter", "cpu-sum"), ("quarter", "gpu-sum")]

    if args.shadow_sweep:
        settings = [("quarter", mode) for mode in ("all", "0.05", "0.2", "0.8", "tile-0.8")]

    def render(name, options, passes=12):
        path = args.output/(name+".pfm")
        start = time.perf_counter()
        subprocess.run([args.renderer, args.scene, path, "32", str(args.seed), "8", "--batch-passes",
                        str(passes), "--compact-mesh", *options], check=True, stdout=subprocess.DEVNULL)
        elapsed = (time.perf_counter()-start)*1000
        meta = json.loads(path.with_suffix(".pfm.json").read_text())
        if meta["batch_passes"] != passes or not meta["compact_mesh"]:
            raise ValueError("unexpected render configuration")
        return read_pfm(path), meta, elapsed

    baseline = ["--rr-depth", "3", "--quarter-indirect", "--coherent-pairs", "--gpu-sum"]
    reference = read_pfm(args.reference) if args.reference else render("reference", baseline if args.shadow_sweep else [])[0]
    records = []
    for i, (fraction, shadow) in enumerate(settings+settings[::-1]):
        name = fraction+"-"+shadow
        flag = "--albedo-budget" if fraction == "albedo" else "--"+fraction+"-indirect"
        options = ["--rr-depth", "3", flag, "--coherent-pairs"]
        if fraction == "guided":
            source = ["--gpu-tiles"] if args.gpu_tiles else ["--indirect-tiles", args.indirect_tiles]
            options = ["--rr-depth", "3", *source, "--coherent-pairs"]
        if args.shadow_sweep:
            options = baseline.copy()
            if shadow != "all":
                options.extend(["--cost-shadow", "--cost-shadow-tau", shadow.split("-")[-1]])
                if shadow.startswith("tile-"):
                    options.append("--shadow-tiles")
        if shadow == "gpu-sum":
            options.append("--gpu-sum")
        if shadow in ("iid", "tile"):
            options.append("--cost-shadow")
        if shadow == "tile":
            options.append("--shadow-tiles")
        repeat = i >= len(settings)
        passes = args.albedo_passes if fraction == "albedo" else 12
        if fraction == "guided":
            passes = args.guided_passes
        sample, meta, elapsed = render(name+("-repeat" if repeat else ""), options, passes)
        if args.shadow_sweep:
            tau = 0 if shadow == "all" else float(shadow.split("-")[-1])
            if (not meta["batch_totals_valid"] or not np.isclose(meta["cost_shadow_tau"], tau)
                    or meta["shadow_tiles"] != shadow.startswith("tile-")):
                raise ValueError("unexpected shadow sweep configuration")
        if args.compare_sums:
            gpu = shadow == "gpu-sum"
            expected = sample.shape[0]*sample.shape[1]*(24 if gpu else 16*passes)
            if meta["gpu_sum"] != gpu or meta["batch_readback_bytes"] != expected:
                raise ValueError("unexpected batch readback")
            if gpu:
                np.testing.assert_array_equal(sample, read_pfm(args.output/"quarter-cpu-sum.pfm"))
        if args.gpu_tiles and meta["gpu_tiles"] != (fraction == "guided"):
            raise ValueError("unexpected GPU tile budget")
        if args.indirect_tiles and meta["indirect_tiles"] != (fraction == "guided"):
            raise ValueError("unexpected tile budget")
        if args.albedo and meta["albedo_budget"] != (fraction == "albedo"):
            raise ValueError("unexpected indirect budget")
        if repeat:
            np.testing.assert_array_equal(sample, read_pfm(args.output/(name+".pfm")))
        row = dict(mode=name, batch_readback_bytes=meta.get("batch_readback_bytes"),
                   renderer_wall_ms=elapsed, gpu_tiles=meta.get("gpu_tiles", False), seed=args.seed, reference=str(args.reference or "internal"), passes=passes, dispatch_ms=meta["gpu_dispatch_ms"],
                   batch_shadow=meta["batch_shadow_rays"] if meta.get("batch_totals_valid") else None,
                   batch_bounce=meta["batch_bounce_rays"] if meta.get("batch_totals_valid") else None,
                   cost_shadow_tau=meta.get("cost_shadow_tau"),
                   last_shadow=meta["shadow_rays"], last_bounce=meta["bounce_rays"],
                   **compare(reference, sample))
        if (args.albedo or guided) and reference.shape == (1080, 1920, 3):
            # Fixed image-space probes for the Bedroom camera, not visibility labels.
            for region, y in (("shade", 967), ("edge", 994), ("lit", 1008)):
                roi = np.s_[y:y+14, 1550:1630]
                row[region+"_rmse"] = float(np.sqrt(np.mean((sample[roi]-reference[roi])**2)))
        records.append(row)
        print(json.dumps(row), flush=True)
    (args.output/"report.json").write_text(json.dumps(records, indent=2))


if __name__ == "__main__":
    main()
