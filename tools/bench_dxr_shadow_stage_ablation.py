"""Stage ablation for DXR shadow traversal; biased output is not a quality result."""
import argparse
import json
import random
import re
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np

from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]
MODES = {
    "dynamic_no_stats": ["--no-stats"],
    "static_no_stats": ["--no-stats", "--static-no-stats"],
    "shadow_ablation": ["--no-stats", "--static-no-stats", "--ablate-no-shadow-traversal"],
}


def hierarchical_ratio_interval(group, numerator, denominator, label):
    by_seed = {}
    for row in group:
        top = row["modes"][numerator]["gpu_ms"]
        bottom = row["modes"][denominator]["gpu_ms"]
        by_seed[row["seed"]] = [a / b for a, b in zip(top, bottom)]
    seeds = sorted(by_seed)
    ratios = [ratio for seed in seeds for ratio in by_seed[seed]]
    rng = random.Random(98713 + sum(map(ord, label)))
    boot = []
    for _ in range(50000):
        sample = []
        for seed in rng.choices(seeds, k=len(seeds)):
            sample.extend(rng.choices(by_seed[seed], k=len(by_seed[seed])))
        boot.append(statistics.median(sample))
    boot.sort()
    return statistics.median(ratios), [boot[int((len(boot) - 1) * .025)],
                                      boot[int((len(boot) - 1) * .975)]]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr-shadow-stage")
    p.add_argument("--sizes", nargs="+", type=int, default=[64, 256, 512])
    p.add_argument("--scenes", nargs="+", choices=["cornell", "many_lights"],
                   default=["cornell", "many_lights"])
    p.add_argument("--seeds", nargs="+", type=int, default=[317, 541, 809, 1009, 1327])
    p.add_argument("--spp", type=int, default=32)
    p.add_argument("--repeats", type=int, default=11)
    args = p.parse_args()
    if args.repeats < 1 or min(args.sizes + [args.spp]) < 1:
        p.error("positive sizes, spp and repeats required")
    out, build = args.out.resolve(), args.build.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    rng = random.Random(2306)
    for scene_name in args.scenes:
        source = (ROOT / "scenes" / f"{scene_name}.rt").read_text(encoding="utf-8-sig")
        for size in args.sizes:
            scene = out / f"{scene_name}-{size}.rt"
            scene.write_text(re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {size} {size}",
                                    source, count=1), encoding="utf-8")
            for seed in args.seeds:
                order = list(MODES)
                rng.shuffle(order)
                images, modes = {}, {}
                for mode in order:
                    image_path = out / "frame.pfm"
                    command = [str(build / "rt_dxr.exe"), str(scene), str(image_path),
                               str(args.spp), str(seed), "6", "--camera-strata",
                               "--resident", str(args.repeats), *MODES[mode]]
                    start = time.perf_counter()
                    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                    process_ms = (time.perf_counter() - start) * 1000
                    pixels = read_pfm(image_path).astype(np.float64)
                    meta = json.loads(Path(str(image_path) + ".json").read_text())
                    if meta["static_no_stats"] != (mode != "dynamic_no_stats"):
                        raise RuntimeError("wrong static no-stats shader selected")
                    if meta["ablate_no_shadow_traversal"] != (mode == "shadow_ablation"):
                        raise RuntimeError("wrong shadow ablation shader selected")
                    images[mode] = pixels
                    modes[mode] = dict(
                        gpu_ms=[v[0] for v in meta["resident_ms"]],
                        submit_wall_ms=[v[1] for v in meta["resident_ms"]],
                        process_ms=process_ms, pso_ms=meta["pso_ms"],
                        as_ms=meta["gpu_as_build_ms"], shader_bytes=meta["shader_bytes"])
                exact_delta = float(np.max(np.abs(images["dynamic_no_stats"] -
                                                   images["static_no_stats"])))
                if exact_delta != 0:
                    raise AssertionError((scene_name, size, seed, "dynamic/static mismatch",
                                          exact_delta))
                diff = images["shadow_ablation"] - images["static_no_stats"]
                rows.append(dict(scene=scene_name, size=size, seed=seed, spp=args.spp,
                                 max_dynamic_static_delta=exact_delta,
                                 ablation_mean_abs_delta=float(np.mean(np.abs(diff))),
                                 ablation_rmse=float(np.sqrt(np.mean(diff * diff))),
                                 ablation_max_abs_delta=float(np.max(np.abs(diff))),
                                 modes=modes, order=order))
                (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n",
                                                  encoding="utf-8")
            group = [r for r in rows if r["scene"] == scene_name and r["size"] == size]
            ratios = [a / b for r in group
                      for a, b in zip(r["modes"]["shadow_ablation"]["gpu_ms"],
                                      r["modes"]["static_no_stats"]["gpu_ms"])]
            delta = statistics.median(r["ablation_rmse"] for r in group)
            print(scene_name, size, "shadow/no-shadow dispatch ratio", round(statistics.median(ratios), 4),
                  "median biased image RMSE", round(delta, 6), flush=True)
    summary = []
    for scene_name in args.scenes:
        for size in args.sizes:
            group = [r for r in rows if r["scene"] == scene_name and r["size"] == size]
            med_gpu = lambda mode: statistics.median(
                x for r in group for x in r["modes"][mode]["gpu_ms"])
            static_dynamic_ratio, static_dynamic_ci = hierarchical_ratio_interval(
                group, "static_no_stats", "dynamic_no_stats", scene_name + str(size) + "static")
            ablation_ratio, ablation_ci = hierarchical_ratio_interval(
                group, "shadow_ablation", "static_no_stats", scene_name + str(size) + "ablation")
            summary.append(dict(
                scene=scene_name, size=size, seeds=[r["seed"] for r in group],
                dynamic_gpu_ms=med_gpu("dynamic_no_stats"),
                static_gpu_ms=med_gpu("static_no_stats"),
                ablation_gpu_ms=med_gpu("shadow_ablation"),
                static_over_dynamic_paired_ratio=static_dynamic_ratio,
                static_over_dynamic_hierarchical_bootstrap_median_95=static_dynamic_ci,
                ablation_over_static_paired_ratio=ablation_ratio,
                ablation_over_static_hierarchical_bootstrap_median_95=ablation_ci,
                median_ablation_abs_rmse=statistics.median(r["ablation_rmse"] for r in group),
                median_ablation_mean_abs_delta=statistics.median(
                    r["ablation_mean_abs_delta"] for r in group),
                shader_bytes={m: group[0]["modes"][m]["shader_bytes"] for m in MODES},
            ))
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n",
                                      encoding="utf-8")


if __name__ == "__main__":
    main()
