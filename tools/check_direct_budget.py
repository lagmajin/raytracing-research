"""Compare equal worst-case error budgets using paired CPU renders."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile

import numpy as np

from reference import read_pfm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build/rt_render.exe" if os.name == "nt" else "build/rt_render")
    parser.add_argument("--spp", type=int, default=64)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--budget", type=float, default=0.01)
    parser.add_argument("--depth", type=int, default=8)
    parser.add_argument("--reference-dir", type=Path)
    parser.add_argument("--report", default="out/direct-budget.json")
    args = parser.parse_args()
    if min(args.spp, args.repeats, args.depth) < 1 or not np.isfinite(args.budget) or args.budget <= 0:
        parser.error("spp, repeats, depth and finite budget must be positive")
    fixed = args.budget / args.depth
    report = {"spp": args.spp, "depth": args.depth, "budget": args.budget,
              "fixed_threshold": fixed, "first_seed": 42, "scenes": {}}
    schedule = random.Random(128)
    modes = {"base": [], "fixed": ["--direct-bound", str(fixed)],
             "budget": ["--direct-budget", str(args.budget)]}
    with tempfile.TemporaryDirectory() as tmp:
        for scene in ("cornell", "fog"):
            truth, noise = None, None
            if args.reference_dir:
                a = read_pfm(args.reference_dir / f"{scene}_ref.pfm").astype(np.float64)
                b = read_pfm(args.reference_dir / f"{scene}_ref2.pfm").astype(np.float64)
                truth, noise = (a + b) / 2, float(np.mean((a - b) ** 2) / 4)
            runs = []
            for repeat in range(args.repeats):
                images, stats = {}, {}
                order = list(modes)
                schedule.shuffle(order)
                for mode in order:
                    path = Path(tmp) / f"{scene}_{mode}.pfm"
                    subprocess.run([args.exe, f"scenes/{scene}.rt", str(path), str(args.spp),
                                    str(42 + repeat), str(args.depth), *modes[mode]],
                                   check=True, stdout=subprocess.DEVNULL)
                    images[mode] = read_pfm(path).astype(np.float64)
                    stats[mode] = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
                run = {"seed": 42 + repeat, "modes": {}}
                for mode in modes:
                    delta = images[mode] - images["base"]
                    max_diff = float(np.max(np.abs(delta)))
                    bound = stats[mode]["max_pixel_omitted_bound"]
                    assert max_diff <= bound + 2e-6, (scene, mode, max_diff, bound)
                    assert bound <= args.budget + 2e-6, (scene, mode, bound)
                    item = {"render_ms": stats[mode]["render_ms"],
                            "shadow_rays": stats[mode]["shadow_rays"],
                            "omitted_samples": stats[mode]["bounded_skipped"],
                            "max_pixel_bound": bound, "max_abs_vs_base": max_diff,
                            "mse_vs_base": float(np.mean(delta ** 2))}
                    if truth is not None:
                        item["mse_vs_reference"] = float(np.mean((images[mode] - truth) ** 2))
                    run["modes"][mode] = item
                runs.append(run)
            summary = {mode: {"median_render_ms": statistics.median(
                r["modes"][mode]["render_ms"] for r in runs),
                "mean_omitted_samples": statistics.mean(
                    r["modes"][mode]["omitted_samples"] for r in runs),
                "mean_mse_vs_base": statistics.mean(r["modes"][mode]["mse_vs_base"] for r in runs)}
                for mode in modes}
            if truth is not None:
                for mode in modes:
                    summary[mode]["mean_mse_vs_reference"] = statistics.mean(
                        r["modes"][mode]["mse_vs_reference"] for r in runs)
            report["scenes"][scene] = {"reference_noise_mse": noise, "summary": summary, "runs": runs}
    output = Path(args.report)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for scene, data in report["scenes"].items():
        print(scene, json.dumps(data["summary"]))


if __name__ == "__main__":
    main()
