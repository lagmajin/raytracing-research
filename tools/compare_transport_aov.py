"""Compare corresponding linear AOVs, not just their sum."""
import argparse
import json
from pathlib import Path

import numpy as np

from transport_aov import LOBES, PASSES, read_pfm


def compare(reference, candidate):
    results = {}
    layers = LOBES if (reference / "diffuse.pfm").exists() else PASSES
    for name in ("beauty", *layers, "combined"):
        a = read_pfm(reference / (name + ".pfm"))
        b = read_pfm(candidate / (name + ".pfm"))
        if a.shape != b.shape:
            raise ValueError(f"{name} resolution mismatch")
        delta = a - b
        results[name] = dict(max_abs=float(np.max(np.abs(delta))),
                             rmse=float(np.sqrt(np.mean(delta**2))),
                             matched=bool(np.allclose(a, b, atol=2e-6, rtol=2e-5)))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    results = compare(args.reference, args.candidate)
    print(json.dumps(results, indent=2))
    if not all(v["matched"] for v in results.values()):
        raise SystemExit("transport comparison failed")
