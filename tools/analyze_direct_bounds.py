"""Paired bootstrap of median CPU render times in a direct-bound report."""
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
        times = np.array([[r["render_ms"]["base"], r["render_ms"]["bound"]]
                          for r in data["runs"]], dtype=float)
        indices = rng.integers(0, len(times), size=(10000, len(times)))
        medians = np.median(times[indices], axis=1)
        ratios = medians[:, 1] / medians[:, 0]
        ratio = np.median(times[:, 1]) / np.median(times[:, 0])
        low, high = np.quantile(ratios, [0.025, 0.975])
        print(f"{scene}: base={np.median(times[:, 0]):.3f} ms, "
              f"bound={np.median(times[:, 1]):.3f} ms, "
              f"ratio={ratio:.4f}, paired 95% interval=[{low:.4f}, {high:.4f}]")


if __name__ == "__main__":
    main()
