"""Summarize paired runs and bootstrap the cost–error ratio."""
import argparse
import json
from pathlib import Path

import numpy as np
from reference import read_pfm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("report", type=Path)
    p.add_argument("--images-root", type=Path, help="Optional directory containing the rendered PFM files")
    p.add_argument("--bootstrap", type=int, default=10000)
    args = p.parse_args()
    data = json.loads(args.report.read_text(encoding="utf-8"))
    rng = np.random.default_rng(90210)
    for scene, result in data["scenes"].items():
        runs = result["runs"]
        n = len(runs["uniform"])
        if n < 2:
            raise ValueError("At least two repeats are needed")
        indices = rng.integers(0, n, size=(args.bootstrap, n))
        def products(rows):
            mse = np.array([r["mse_minus_reference_noise"] for r in rows])
            ms = np.array([r["render_ms"] for r in rows])
            return np.mean(mse[indices], axis=1)*np.median(ms[indices], axis=1)
        base = products(runs["uniform"])
        images = args.images_root or args.report.parent
        has_images = (images / scene / "ref_7101.pfm").exists()
        truth = (sum(read_pfm(images / scene / f"ref_{seed}.pfm") for seed in (7101, 7102))/2
                 if has_images else None)
        print(f"\n{scene} (pilot: {result.get('pilot_choice', 'unknown')})")
        for mode, rows in runs.items():
            ratio = products(rows)/np.maximum(base, 1e-30)
            lo, hi = np.quantile(ratio, [0.025, 0.975])
            print(f"{mode:8} J ratio bootstrap 95% [{lo:.3f}, {hi:.3f}]")
            if truth is not None:
                errors = []
                for rep in range(n):
                    image = read_pfm(images / scene / f"{mode}_rep{rep}.pfm")
                    errors.append(np.mean(image-truth, axis=(0, 1)))
                print(f"  mean RGB error {np.mean(errors, axis=0)}")
            if "matched_trials" in result:
                for kind in ("time", "quality"):
                    s = result["matched_trials"][mode][f"{kind}_summary"]
                    print(f"  {kind}: {s['median_render_ms']:.1f} ms, "
                          f"corrected MSE {s['mean_corrected_mse']:.6g}")


if __name__ == "__main__":
    main()
