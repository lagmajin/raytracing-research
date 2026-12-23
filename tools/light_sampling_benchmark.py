"""Compare light selection PDFs using independent Mitsuba references and paired runs."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time

import numpy as np
from make_lights import make_scene
from reference import read_pfm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build/rt_render.exe" if sys.platform == "win32" else "build/rt_render")
    p.add_argument("--out", default="out/light_sampling")
    p.add_argument("--side", type=int, default=6)
    p.add_argument("--spp", type=int, default=64)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--reference-spp", type=int, default=2048)
    p.add_argument("--match-budgets", action="store_true")
    args = p.parse_args()
    if min(args.spp, args.repeats, args.reference_spp) < 1 or not 1 <= args.side <= 20:
        p.error("invalid sample count, repetitions or grid size")
    root = Path(__file__).resolve().parents[1]
    exe, out = (root / args.exe).resolve(), (root / args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    report = {"spp": args.spp, "repeats": args.repeats, "reference_spp": args.reference_spp,
              "side": args.side, "scenes": {}}
    modes = ("uniform", "power", "spatial")
    schedule = random.Random(117)

    for pattern in ("uniform", "graded", "occluded"):
        folder = out / pattern
        folder.mkdir(exist_ok=True)
        scene = folder / "scene.rt"
        scene.write_text(make_scene(args.side, pattern), encoding="utf-8")
        refs = []
        for seed in (7101, 7102):
            path = folder / f"ref_{seed}.pfm"
            subprocess.run([sys.executable, str(root / "tools/reference.py"), "render", str(scene), str(path),
                            "--spp", str(args.reference_spp), "--depth", "8", "--seed", str(seed)],
                           check=True, stdout=subprocess.DEVNULL)
            refs.append(read_pfm(path))
        truth = (refs[0]+refs[1])/2
        reference_noise = float(np.mean((refs[0]-refs[1])**2)/4)

        def run(mode, spp, seed, tag):
            path = folder / f"{mode}_{tag}.pfm"
            t0 = time.perf_counter()
            subprocess.run([str(exe), str(scene), str(path), str(spp), str(seed), "8",
                            "--light-sampling", mode], check=True, stdout=subprocess.DEVNULL)
            wall_ms = (time.perf_counter()-t0)*1000
            stats = json.loads(Path(str(path)+".json").read_text(encoding="utf-8"))
            mse = float(np.mean((read_pfm(path)-truth)**2))
            return {"spp": spp, "seed": seed, "render_ms": stats["render_ms"],
                    "wall_ms": wall_ms, "build_ms": stats["build_ms"], "mse": mse,
                    "mse_minus_reference_noise": max(0.0, mse-reference_noise),
                    "light_weight_evaluations": stats["light_weight_evaluations"],
                    "shadow_rays": stats["shadow_rays"], "box_tests": stats["box_tests"]}

        for mode in modes:
            run(mode, 1, 91, "warmup")
        records = {mode: [] for mode in modes}
        for rep in range(args.repeats):
            order = list(modes)
            schedule.shuffle(order)
            for mode in order:
                records[mode].append(run(mode, args.spp, 100+rep, f"rep{rep}"))

        def summarize(rows):
            return {"median_render_ms": statistics.median(r["render_ms"] for r in rows),
                    "median_wall_ms": statistics.median(r["wall_ms"] for r in rows),
                    "mean_mse": statistics.mean(r["mse"] for r in rows),
                    "mean_corrected_mse": statistics.mean(r["mse_minus_reference_noise"] for r in rows)}

        summary = {mode: summarize(rows) for mode, rows in records.items()}
        for row in summary.values():
            row["mse_time_product"] = row["mean_corrected_mse"]*row["median_render_ms"]
        result = {"reference_noise_estimate": reference_noise, "summary": summary, "runs": records,
                  "pilot_choice": min(modes, key=lambda mode: summary[mode]["mse_time_product"])}
        if args.match_budgets:
            base = summary["uniform"]
            matches = {}
            for mode in modes:
                s = summary[mode]
                time_spp = max(1, min(8192, round(args.spp*base["median_render_ms"]/s["median_render_ms"])))
                quality_spp = max(1, min(8192, round(args.spp*s["mean_corrected_mse"] /
                                  max(base["mean_corrected_mse"], 1e-30))))
                matches[mode] = {"time_target_spp": time_spp, "quality_target_spp": quality_spp,
                                 "time_runs": [], "quality_runs": []}
            for rep in range(args.repeats):
                jobs = [(mode, kind) for mode in modes for kind in ("time", "quality")]
                schedule.shuffle(jobs)
                for mode, kind in jobs:
                    spp = matches[mode][f"{kind}_target_spp"]
                    seed = (500 if kind == "time" else 600)+rep
                    matches[mode][f"{kind}_runs"].append(run(mode, spp, seed, f"{kind}{rep}"))
            for row in matches.values():
                row["time_summary"] = summarize(row["time_runs"])
                row["quality_summary"] = summarize(row["quality_runs"])
            result["matched_trials"] = matches
        report["scenes"][pattern] = result
        print(pattern, json.dumps(summary, indent=2))
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report: {out / 'report.json'}")


if __name__ == "__main__":
    main()
