"""Paired bootstrap for fixed-threshold and path-budget CPU experiments."""
import argparse
import json
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    rng = np.random.default_rng(42)
    for scene, data in report["scenes"].items():
        runs = data["runs"]
        indices = rng.integers(0, len(runs), size=(10000, len(runs)))
        fixed = [r["modes"]["fixed"] for r in runs]
        budget = [r["modes"]["budget"] for r in runs]
        print(scene)
        for key, statistic in (("render_ms", np.median), ("omitted_samples", np.mean),
                               ("mse_vs_reference", np.mean)):
            if key not in fixed[0]:
                continue
            a = np.array([[f[key], b[key]] for f, b in zip(fixed, budget)], dtype=float)
            center = statistic(a, axis=0)
            samples = statistic(a[indices], axis=1)
            if center[0] == 0 or np.any(samples[:, 0] == 0):
                print(f"  {key}: fixed={center[0]:.6g}, budget={center[1]:.6g}")
                continue
            low, high = np.quantile(samples[:, 1] / samples[:, 0], [0.025, 0.975])
            print(f"  {key}: fixed={center[0]:.6g}, budget={center[1]:.6g}, "
                  f"ratio={center[1]/center[0]:.4f}, paired 95%=[{low:.4f}, {high:.4f}]")


if __name__ == "__main__":
    main()
