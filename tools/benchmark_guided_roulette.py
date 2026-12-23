"""Compare throughput and light-proxy path roulette with independent Mitsuba references."""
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
    parser.add_argument("--reference-dir", required=True, type=Path)
    parser.add_argument("--spp", type=int, default=64)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--report", type=Path, default=Path("out/guided-roulette.json"))
    args = parser.parse_args()
    if args.spp < 1 or args.repeats < 2:
        parser.error("positive spp and at least two repeats required")
    modes = {"base": ["--rr-depth", "3"], "no_rr": []}
    for target in (0.1, 1, 5):
        modes[f"guide_{target:g}"] = ["--rr-depth", "3", "--rr-guide", str(target)]
    report = {"spp": args.spp, "depth": 8, "first_seed": 2000, "scenes": {}}
    order_rng = random.Random(332)
    with tempfile.TemporaryDirectory() as tmp:
        for scene in ("cornell", "fog"):
            refs = [read_pfm(args.reference_dir / f"{scene}_{s}.pfm").astype(np.float64)
                    for s in ("ref", "ref2")]
            runs = []
            for repeat in range(args.repeats):
                order = list(modes)
                order_rng.shuffle(order)
                row = {"seed": 2000 + repeat, "modes": {}}
                for mode in order:
                    path = Path(tmp) / f"{scene}_{mode}.pfm"
                    subprocess.run([args.exe, f"scenes/{scene}.rt", str(path), str(args.spp),
                                    str(2000 + repeat), "8", *modes[mode]],
                                   check=True, stdout=subprocess.DEVNULL)
                    image = read_pfm(path).astype(np.float64)
                    stats = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
                    row["modes"][mode] = {
                        "render_ms": stats["render_ms"], "build_ms": stats["build_ms"],
                        "bounce_rays": stats["bounce_rays"], "shadow_rays": stats["shadow_rays"],
                        "path_roulette_tests": stats["path_roulette_tests"],
                        "path_roulette_killed": stats["path_roulette_killed"],
                        "guide_light_evaluations": stats["guide_light_evaluations"],
                        "corrected_mse": float(np.mean((image - refs[0]) * (image - refs[1])))}
                runs.append(row)
            summary = {}
            for mode in modes:
                rows = [r["modes"][mode] for r in runs]
                summary[mode] = {key: statistics.mean(r[key] for r in rows)
                                 for key in rows[0] if key != "render_ms"}
                summary[mode]["median_render_ms"] = statistics.median(r["render_ms"] for r in rows)
            report["scenes"][scene] = {
                "reference_noise_mse": float(np.mean((refs[0] - refs[1]) ** 2) / 4),
                "summary": summary, "runs": runs}
            print(scene, json.dumps(summary), flush=True)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
