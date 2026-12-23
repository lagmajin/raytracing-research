"""Paired bootstrap for CPU roulette measurements with corrected MSE."""
import argparse
import json
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    rng = np.random.default_rng(42)
    result = {}
    for scene, data in report["scenes"].items():
        runs = data["runs"]
        indices = rng.integers(0, len(runs), size=(10000, len(runs)))
        base = np.array([[r["modes"]["base"]["render_ms"], r["modes"]["base"].get("corrected_mse", np.nan)]
                         for r in runs])
        result[scene] = {}
        for mode in data["summary"]:
            values = np.array([[r["modes"][mode]["render_ms"],
                                r["modes"][mode].get("corrected_mse", np.nan)] for r in runs])
            time_ratio = np.median(values[:, 0]) / np.median(base[:, 0])
            times = np.median(values[indices, 0], axis=1) / np.median(base[indices, 0], axis=1)
            row = {"time_ratio": float(time_ratio),
                   "time_ratio_95": np.quantile(times, [0.025, 0.975]).tolist()}
            if np.all(np.isfinite(base[:, 1])) and np.mean(base[:, 1]) > 0:
                mse_ratio = np.mean(values[:, 1]) / np.mean(base[:, 1])
                mses = np.mean(values[indices, 1], axis=1) / np.mean(base[indices, 1], axis=1)
                row.update({"mse_ratio": float(mse_ratio),
                            "mse_ratio_95": np.quantile(mses, [0.025, 0.975]).tolist(),
                            "time_mse_ratio": float(time_ratio * mse_ratio),
                            "time_mse_ratio_95": np.quantile(times * mses, [0.025, 0.975]).tolist()})
            result[scene][mode] = row
            print(scene, mode, json.dumps(row))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
