"""Descriptive independent-seed bootstrap for held-out matched-quality results."""
from itertools import product
import json
from pathlib import Path
import numpy as np


def bootstrap_means(values):
    values = np.asarray(values, dtype=float)
    indices = np.asarray(list(product(range(len(values)), repeat=len(values))))
    return values[indices].mean(axis=1)


def analyze(data):
    rows = data["rows"]
    groups = {}
    for row in rows:
        groups.setdefault((row["method"], row["spp"]), []).append(row)
    means = {key: bootstrap_means([r["quality"]["corrected_mse"] for r in group])
             for key, group in groups.items()}
    raw_spp = sorted(spp for method, spp in groups if method == "raw")
    output = []
    for (method, spp), den in sorted(means.items()):
        if method == "raw":
            continue
        comparisons = []
        for p in raw_spp:
            diff = means["raw", p][:, None] - den[None, :]
            comparisons.append(dict(raw_spp=p, bootstrap_fraction_raw_no_worse=float(np.mean(diff <= 0)),
                                    difference_interval=np.quantile(diff, [.025, .975]).tolist()))
        conservative = next((c["raw_spp"] for c in comparisons
                             if c["bootstrap_fraction_raw_no_worse"] >= .975), None)
        output.append(dict(scene=data["scene"], method=method, spp=spp,
                           conservative_raw_spp=conservative, comparisons=comparisons))
    return output


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    print(json.dumps([row for path in args.results
                      for row in analyze(json.loads(path.read_text(encoding="utf-8")))], indent=2))
