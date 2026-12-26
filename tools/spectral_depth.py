"""Measure the cost of a depth sweep and the visible tail of the same spectral paths."""
import argparse
import json
from pathlib import Path
import random
import subprocess
from time import perf_counter

import numpy as np

from reference import read_pfm, read_scene
from spectral_metrics import difference
from spectral_report import sphere_masks
from spectral_scene import patch_masks


def render(args, folder, seed, depth, *, tails=False):
    snapshot = depth is None
    cutoff = args.depths[-1] if snapshot else depth
    exe = args.build / ("rt_render" if args.backend == "cpu" else "rt_dxr")
    label = "tails" if tails else "shared" if snapshot else depth
    field = "spectral_tails" if tails else "spectral_depths"
    path = folder / f"{seed}-{label}.pfm"
    cmd = [str(exe.resolve()), str(args.out/"room.rt"), str(path), str(args.spp),
           str(seed), str(cutoff), "--camera-iid", "--spectral-table",
           str(args.out/f"{args.lamp}-full.txt")]
    if args.backend == "cpu":
        cmd += ["--workers", str(args.workers)]
    if args.resident:
        cmd += ["--resident", str(args.resident)]
    if snapshot:
        cmd.extend(["--"+field.replace("_", "-"), ",".join(map(str, args.depths[:-1]))])
    start = perf_counter()
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    process = (perf_counter()-start)*1000
    stats = json.loads(Path(str(path)+".json").read_text(encoding="utf-8"))
    if stats.get("color_space") != "XYZ" or stats.get(field, []) != (
            args.depths[:-1] if snapshot else []):
        raise ValueError("wrong renderer configuration")
    gpu = args.backend == "dxr"
    elapsed = stats["gpu_dispatch_ms" if gpu else "render_ms"]
    if args.resident:
        samples = np.array(stats["resident_ms"])
        elapsed = float(np.median(samples[:, 0] if gpu else samples))
    images = {cutoff: read_pfm(path)}
    for d in stats.get(field, []):
        suffix = "tail" if tails else "d"
        images[d] = read_pfm(str(path)+f".{suffix}{d}.pfm")
    if any(not np.isfinite(v).all() or np.min(v)<0 for v in images.values()):
        raise ValueError("invalid spectral image")
    return images, {"render_ms": elapsed, "process_ms": process, "build_ms": stats["spectral_build_ms"],
                    "shadow": stats["shadow_rays"], "bounce": stats["bounce_rays"],
                    "primary": images[cutoff].shape[0]*images[cutoff].shape[1]*args.spp,
                    "states": stats["spectral_states"], "steps": stats["spectral_transitions"],
                    "filename": path.name}


def depth_errors(images, masks):
    longest = images[max(images)]
    y = longest[..., 1]
    valid = y > .001
    if not valid.any():
        raise ValueError("no lit pixels")
    report = {"valid_pixels": int(valid.sum()), "threshold": .001, "depths": {}}
    for d in sorted(images):
        img = images[d]
        shortfall = (y[valid]-img[..., 1][valid])/y[valid]
        de = difference(img[valid], longest[valid])
        q = [.5, .95, .99, 1.]
        item = {"Y": float(img[..., 1].mean()), "Y_lost": float(1-img[..., 1].sum()/y.sum()),
                "Y_lost_quantiles": np.quantile(shortfall, q).tolist(),
                "delta_e_quantiles": np.quantile(de, q).tolist(),
                "fraction_over_1": float(np.mean(de > 1)), "regions": {}}
        for name, mask in masks.items():
            m = mask & valid
            if not m.any():
                continue
            item["regions"][name] = {
                "Y_lost": float(1-img[m, 1].sum()/y[m].sum()),
                "delta_e": float(difference(img[m].mean(axis=0), longest[m].mean(axis=0))),
                "p95_delta_e": float(np.quantile(difference(img[m], longest[m]), .95))}
        report["depths"][d] = item
    return report


def tail_errors(prefixes, tails):
    """Compare a subtraction of two rounded PFM values to direct suffix sums."""
    last = max(prefixes[0])
    cutoff = {}
    for d in sorted(prefixes[0])[:-1]:
        direct = np.stack([image[d][..., 1] for image in tails])
        total = np.stack([image[last][..., 1] for image in prefixes])
        delta = np.stack([image[last][..., 1]-image[d][..., 1] for image in prefixes])
        active = direct > 0
        means = direct.sum(axis=(1, 2))/total.sum(axis=(1, 2))
        cutoff[d] = {"direct_fraction": float(direct.sum()/total.sum()),
                     "min_max_fraction": [float(means.min()), float(means.max())],
                     "subtract_fraction": float(delta.sum()/total.sum()),
                     "nonzero": int(active.sum()), "zero_after_subtraction": int((active & (delta == 0)).sum()),
                     "lost_energy_fraction": float(direct[delta == 0].sum()/direct.sum()) if active.any() else None,
                     "relative_l1_error": float(np.abs(direct-delta).sum()/direct.sum()) if active.any() else None}
    return cutoff


def measure(args):
    tag = "-".join(map(str, args.depths))
    folder = args.out/(f"depths-{args.backend}-{args.lamp}-{tag}-{args.spp}-r{args.resident}"
                       + ("-shared" if args.shared_only else "") + ("-tails" if args.tails else ""))
    folder.mkdir(exist_ok=True, parents=True)
    rng = random.Random(9831)
    rows, frames, suffixes = [], [], []
    for seed in args.seeds:
        order = [None] if args.shared_only else [*args.depths, None]
        rng.shuffle(order)
        separate, report = {}, {}
        for d in order:
            images, timing = render(args, folder, seed, d)
            if d is None:
                shared, cost = images, timing
            else:
                separate[d] = images[d]
                report[d] = timing
        row = {"seed": seed, "order": order, "separate": report, "snapshot": cost}
        previous = 0
        for d in args.depths:
            if np.any(shared[d] < previous-1.e-6):
                raise AssertionError("a longer nonnegative path lost energy")
            previous = shared[d]
            if separate:
                error = float(np.max(np.abs(shared[d]-separate[d])))
                if error > 4.e-6:
                    raise AssertionError(f"depth {d} max absolute error {error:g}")
                report[d]["max_abs"] = error
        if report and any(report[args.depths[-1]][k] != cost[k] for k in ("shadow", "bounce")):
            raise AssertionError("unexpected difference in ray count")
        if args.tails:
            tail, tail_cost = render(args, folder, seed, None, tails=True)
            gap = float(np.max(abs(tail[args.depths[-1]]-shared[args.depths[-1]])))
            if gap > 4.e-6 or any(cost[k] != tail_cost[k] for k in ("shadow", "bounce")):
                raise AssertionError("path changes between prefix and suffix accumulation")
            row.update(tails=tail_cost, max_total_difference=gap)
            suffixes.append(tail)
        rows.append(row)
        frames.append(shared)
        print(f"{seed}: {cost['render_ms']:.3f} ms, {len(order)} runs", flush=True)
    mean = {d: np.mean([f[d] for f in frames], axis=0) for d in args.depths}
    scene = read_scene(args.out/"room.rt")
    masks = patch_masks(scene["size"][0])
    masks.update(sphere_masks(scene))
    summary = depth_errors(mean, masks)
    if args.tails:
        summary["tails"] = tail_errors(frames, suffixes)
    if not args.shared_only:
        times = {}
        for key in ("render_ms", "process_ms", "build_ms", "primary", "bounce", "shadow"):
            base = np.array([sum(x[key] for x in r["separate"].values()) for r in rows])
            cost = np.array([r["snapshot"][key] for r in rows])
            ratio = np.divide(cost, base, out=np.ones_like(cost, dtype=float), where=base > 0)
            times[key] = {"separate": float(np.median(base)), "shared": float(np.median(cost)),
                          "ratio": np.quantile(ratio, [0, .5, 1]).tolist()}
        summary["cost"] = times
        summary["max_abs"] = max(r["separate"][d]["max_abs"] for d in args.depths for r in rows)
    paths = {d: args.out/f"mi-{args.lamp}-d{d}.pfm" for d in args.depths}
    if all(p.exists() for p in paths.values()):
        mi = {d: read_pfm(p) for d, p in paths.items()}
        summary["mitsuba"] = depth_errors(mi, masks)
        for d, v in mean.items():
            summary["depths"][d]["rel_rmse_vs_mitsuba"] = float(np.linalg.norm(v-mi[d])/np.linalg.norm(mi[d]))
    data = {"parameters": vars(args), "summary": summary, "runs": rows}
    (folder/"results.json").write_text(json.dumps(data, indent=2, allow_nan=False, default=str),
                                       encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/objects"))
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--backend", choices=["cpu", "dxr"], default="dxr")
    parser.add_argument("--spp", type=int, default=256)
    parser.add_argument("--seeds", type=int, nargs="+", default=[379, 503, 751, 919, 1117])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--depths", type=int, nargs="+", default=[2, 6, 10, 15, 21])
    parser.add_argument("--resident", type=int, default=0)
    parser.add_argument("--lamp", choices=["broad", "narrow"], default="narrow")
    parser.add_argument("--tails", action="store_true", help="measure rounding by separately accumulating later contributions")
    parser.add_argument("--shared-only", action="store_true", help="skip separate verification and timing")
    args = parser.parse_args()
    if (not 2 <= len(args.depths) <= 5 or min(args.depths) < 1
            or args.depths != sorted(set(args.depths))):
        parser.error("supply two to five increasing positive depths including the final cutoff")
    if len(args.seeds) != len(set(args.seeds)):
        parser.error("seeds must be distinct")
    measure(args)
