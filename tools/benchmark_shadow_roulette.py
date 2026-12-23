"""Paired CPU renders for deterministic and stochastic shadow skipping."""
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
    parser.add_argument("--taus", type=float, nargs="+", default=[0.005, 0.02, 0.1, 0.5])
    parser.add_argument("--reference-dir", type=Path)
    parser.add_argument("--report", default="out/shadow-roulette.json")
    parser.add_argument("--pair-camera", action="store_true")
    args = parser.parse_args()
    if args.spp < 1 or args.repeats < 2 or any(not np.isfinite(t) or t <= 0 for t in args.taus):
        parser.error("positive spp and taus, and at least two repeats are required")
    if len(set(args.taus)) != len(args.taus):
        parser.error("taus must be distinct")
    modes = {"base": []}
    for tau in args.taus:
        modes[f"fixed_{tau:g}"] = ["--direct-bound", str(tau)]
        modes[f"roulette_{tau:g}"] = ["--shadow-roulette", str(tau)]
    if len(modes) != 1 + 2 * len(args.taus):
        parser.error("taus must have distinct printable names")
    if args.pair_camera:
        modes = {name: flags for name, flags in modes.items() if not name.startswith("fixed_")}
        modes.update({name + "_paired": flags + ["--antithetic-camera"] for name, flags in modes.items()})
    report = {"spp": args.spp, "depth": 8, "first_seed": 42, "taus": args.taus,
              "repeats": args.repeats, "scenes": {}}
    schedule = random.Random(128)
    with tempfile.TemporaryDirectory() as tmp:
        for scene in ("cornell", "fog"):
            refs = None
            if args.reference_dir:
                refs = [read_pfm(args.reference_dir / f"{scene}_{suffix}.pfm").astype(np.float64)
                        for suffix in ("ref", "ref2")]
            images = {mode: [] for mode in modes}
            runs = []
            for repeat in range(args.repeats):
                order = list(modes)
                schedule.shuffle(order)
                pixels, stats = {}, {}
                for mode in order:
                    path = Path(tmp) / f"{scene}_{mode}.pfm"
                    subprocess.run([args.exe, f"scenes/{scene}.rt", str(path), str(args.spp),
                                    str(42 + repeat), "8", *modes[mode]],
                                   check=True, stdout=subprocess.DEVNULL)
                    pixels[mode] = read_pfm(path).astype(np.float64)
                    stats[mode] = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
                run = {"seed": 42 + repeat, "modes": {}}
                for mode in modes:
                    image = pixels[mode]
                    images[mode].append(image)
                    delta = image - pixels["base"]
                    s = stats[mode]
                    item = {"render_ms": s["render_ms"], "shadow_rays": s["shadow_rays"],
                            "bounded_skipped": s["bounded_skipped"],
                            "roulette_tests": s["roulette_tests"], "roulette_skipped": s["roulette_skipped"],
                            "mse_vs_base": float(np.mean(delta ** 2)),
                            "mean_delta_rgb_vs_base": np.mean(delta, axis=(0, 1)).tolist()}
                    if refs:
                        item["corrected_mse"] = float(np.mean((image - refs[0]) * (image - refs[1])))
                    run["modes"][mode] = item
                runs.append(run)
            summary = {}
            for mode in modes:
                values = np.stack(images[mode])
                variance = float(np.mean(np.var(values, axis=0, ddof=1)))
                rows = [run["modes"][mode] for run in runs]
                item = {"median_render_ms": statistics.median(r["render_ms"] for r in rows),
                        "mean_shadow_rays": statistics.mean(r["shadow_rays"] for r in rows),
                        "sample_variance": variance,
                        "mean_mse_vs_base": statistics.mean(r["mse_vs_base"] for r in rows)}
                if refs:
                    item["mean_corrected_mse"] = statistics.mean(r["corrected_mse"] for r in rows)
                    mean_image = np.mean(values, axis=0)
                    item["estimated_bias_squared"] = float(
                        np.mean((mean_image - refs[0]) * (mean_image - refs[1])) - variance / args.repeats)
                summary[mode] = item
            report["scenes"][scene] = {"reference_noise_mse": (
                float(np.mean((refs[0] - refs[1]) ** 2) / 4) if refs else None),
                "summary": summary, "runs": runs}
    out = Path(args.report)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for scene, data in report["scenes"].items():
        print(scene, json.dumps(data["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
