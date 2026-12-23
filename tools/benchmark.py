"""Paired CPU/DXR experiments against a linear Mitsuba reference."""
import argparse
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import sys

import numpy as np
from reference import metrics, read_pfm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scene", default="scenes/cornell.rt")
    p.add_argument("--backend", choices=["cpu", "dxr"], default="cpu")
    p.add_argument("--exe")
    p.add_argument("--spp", type=int, default=128)
    p.add_argument("--depth", type=int, default=8)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--reference")
    p.add_argument("--reference-spp", type=int, default=2048)
    p.add_argument("--out", default="out/benchmark")
    p.add_argument("--match-budgets", action="store_true")
    args = p.parse_args()
    if min(args.spp, args.depth, args.repeats, args.reference_spp) < 1:
        p.error("spp, depth and repeats must be positive")
    exe = args.exe or ("build/rt_dxr.exe" if args.backend == "dxr" else "build/rt_render.exe")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    ref_path = Path(args.reference) if args.reference else out / "reference.pfm"
    if not args.reference:
        subprocess.run([sys.executable, "tools/reference.py", "render", args.scene, str(ref_path),
                        "--spp", str(args.reference_spp), "--depth", str(args.depth), "--seed", "3101"], check=True)
    ref = read_pfm(ref_path)
    configs = {"eager": ["--eager-shadows"], "skip_zero": [],
               "bound_001": ["--direct-bound", "0.01"], "bound_01": ["--direct-bound", "0.1"]}
    if args.backend == "cpu":
        configs["brute"] = ["--brute"]
        configs["quantized"] = ["--quantized-bvh"]
        configs["bsdf_only"] = ["--no-nee"]
    else:
        configs["wave_stats"] = ["--wave-stats"]
        configs["no_stats"] = ["--no-stats"]

    def run(name, spp, seed, tag):
        path = out / f"{name}_{tag}.pfm"
        subprocess.run([exe, args.scene, str(path), str(spp), str(seed), str(args.depth),
                        *configs[name]], check=True, stdout=subprocess.DEVNULL)
        stats = json.loads(Path(str(path) + ".json").read_text())
        image = read_pfm(path)
        ms = stats["render_ms" if args.backend == "cpu" else "gpu_dispatch_ms"]
        return {"spp": spp, "seed": seed, "ms": ms,
                "relative_rmse": metrics(image, ref)["relative_rmse"],
                "stats": stats}, image

    # Warm up the device and compiler caches before collecting timed runs.
    run("skip_zero", 1, 77, "warmup")
    records = {name: [] for name in configs}
    paired = {}
    schedule = random.Random(128)
    for rep in range(args.repeats):
        names = list(configs)
        schedule.shuffle(names)
        images = {}
        for name in names:
            rec, images[name] = run(name, args.spp, 100 + rep, f"rep{rep}")
            records[name].append(rec)
        base = images["skip_zero"]
        for name in names:
            diff = base - images[name]
            paired.setdefault(name, []).append({
                "max_abs_difference": float(np.max(np.abs(diff))),
                "rmse_vs_paired": float(np.sqrt(np.mean(diff ** 2))),
                "max_pixel_omitted_bound": records[name][-1]["stats"].get("max_pixel_omitted_bound", 0)})
        for name in ("eager", "brute", "quantized", "wave_stats", "no_stats"):
            if name in images and np.max(np.abs(base - images[name])) > 2e-5:
                raise RuntimeError(f"{name} differs from the paired baseline")
        for name in ("bound_001", "bound_01"):
            bound = records[name][-1]["stats"]["max_pixel_omitted_bound"]
            if np.max(np.abs(base - images[name])) > bound + 2e-5:
                raise RuntimeError(f"{name} exceeds the reported bound")

    med = lambda rows, key: statistics.median(r[key] for r in rows)
    matched = {}
    if args.match_budgets:
        target_ms = med(records["skip_zero"], "ms")
        target_error = med(records["skip_zero"], "relative_rmse")
        for name in configs:
            if name == "skip_zero":
                continue
            def tune(kind):
                spp = args.spp
                trials = []
                for attempt in range(3):
                    row, _ = run(name, spp, 400 + attempt, f"{kind}{attempt}")
                    trials.append(row)
                    value = row["ms" if kind == "time" else "relative_rmse"]
                    target = target_ms if kind == "time" else target_error
                    if value is None or value <= 0:
                        break
                    if abs(value / target - 1) <= 0.05:
                        break
                    ratio = target / value
                    if kind == "quality":
                        # A noisy estimate above the target may have a bias floor.
                        # Increase samples and report failure if the target remains out of reach.
                        ratio = max(2.0, (value / target) ** 2) if value > 1.05*target else (value / target) ** 2
                    next_spp = max(1, min(8192, round(spp * ratio)))
                    if next_spp == spp:
                        break
                    spp = next_spp
                return trials
            times, quality = tune("time"), tune("quality")
            matched[name] = {"time_trials": times, "quality_trials": quality,
                             "time_within_5pct": abs(times[-1]["ms"]/target_ms-1) <= 0.05,
                             "quality_within_5pct": abs(quality[-1]["relative_rmse"]/target_error-1) <= 0.05,
                             "quality_target_met": quality[-1]["relative_rmse"] <= target_error}
        matched["targets"] = {"ms": target_ms, "relative_rmse": target_error}
    report = {"scene": args.scene, "backend": args.backend, "depth": args.depth,
              "reference": str(ref_path), "records": records, "paired": paired,
              "matched_budget_trials": matched}
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    for name, rows in records.items():
        print(f"{name:12} median_ms={med(rows, 'ms'):.4g} "
              f"median_rel_rmse={med(rows, 'relative_rmse'):.4g} "
              f"paired_max={max(r['max_abs_difference'] for r in paired[name]):.4g}")
    print(out / "report.json")


if __name__ == "__main__":
    main()
