"""Validate pilot-selected shadow roulette at time and quality targets."""
import argparse
import json
import math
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
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--reference-dir", type=Path, required=True)
    parser.add_argument("--exe", default="build/rt_render.exe" if os.name == "nt" else "build/rt_render")
    parser.add_argument("--tau", type=float, default=0.5)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--report", default="out/shadow-roulette-budgets.json")
    args = parser.parse_args()
    if args.repeats < 2 or not math.isfinite(args.tau) or args.tau <= 0:
        parser.error("positive tau and at least two repeats required")
    pilot = json.loads(args.pilot.read_text(encoding="utf-8"))
    key = f"roulette_{args.tau:g}"
    report = {"pilot": str(args.pilot), "tau": args.tau, "first_seed": 1000, "scenes": {}}
    schedule = random.Random(821)
    with tempfile.TemporaryDirectory() as tmp:
        for scene, data in pilot["scenes"].items():
            base, rr = data["summary"]["base"], data["summary"][key]
            n = pilot["spp"]
            time_spp = max(1, round(n * base["median_render_ms"] / rr["median_render_ms"]))
            quality_spp = max(1, math.ceil(n * rr["sample_variance"] / base["sample_variance"]))
            modes = {"base": (n, []), "time_target": (time_spp, ["--shadow-roulette", str(args.tau)]),
                     "quality_target": (quality_spp, ["--shadow-roulette", str(args.tau)])}
            refs = [read_pfm(args.reference_dir / f"{scene}_{suffix}.pfm").astype(np.float64)
                    for suffix in ("ref", "ref2")]
            runs = []
            for repeat in range(args.repeats):
                order = list(modes)
                schedule.shuffle(order)
                row = {"seed": 1000 + repeat, "modes": {}}
                for mode in order:
                    spp, flags = modes[mode]
                    path = Path(tmp) / f"{scene}_{mode}.pfm"
                    subprocess.run([args.exe, f"scenes/{scene}.rt", str(path), str(spp),
                                    str(1000 + repeat), str(pilot["depth"]), *flags],
                                   check=True, stdout=subprocess.DEVNULL)
                    image = read_pfm(path).astype(np.float64)
                    stats = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
                    row["modes"][mode] = {
                        "render_ms": stats["render_ms"], "shadow_rays": stats["shadow_rays"],
                        "corrected_mse": float(np.mean((image - refs[0]) * (image - refs[1])))}
                runs.append(row)
            summary = {mode: {"spp": spp,
                              "median_render_ms": statistics.median(r["modes"][mode]["render_ms"] for r in runs),
                              "mean_corrected_mse": statistics.mean(r["modes"][mode]["corrected_mse"] for r in runs),
                              "mean_shadow_rays": statistics.mean(r["modes"][mode]["shadow_rays"] for r in runs)}
                       for mode, (spp, _) in modes.items()}
            report["scenes"][scene] = {"summary": summary, "runs": runs}
            print(scene, json.dumps(summary))
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
