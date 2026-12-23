"""Compare Gaussian quadrature at a visibility discontinuity with a split integral."""
import argparse
import json
import math
from pathlib import Path
from statistics import NormalDist

import numpy as np


def survival(x):
    return 0.5 * math.erfc(x / math.sqrt(2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="out/gaussian_quadrature.json")
    args = parser.parse_args()
    normal = NormalDist()
    a = 0.7
    rows = []
    for m in (4, 8, 16, 32, 64, 128):
        nodes, weights = np.polynomial.hermite.hermgauss(m)
        x = math.sqrt(2) * nodes
        w = weights / math.sqrt(math.pi)
        smooth = float(w @ np.exp(-a*x))
        u, v = np.polynomial.legendre.leggauss(m)
        u, v = (u+1)/2, v/2
        for z in (-0.35, 0.0, 0.35, 1.5):
            truth = math.exp(a*a/2) * survival(z+a)
            unsplit = float(w @ (np.exp(-a*x) * (x > z)))
            # Integrate over the Gaussian tail via its conditional quantile.
            # This requires a known threshold and inverse CDF evaluations.
            tail = survival(z)
            quantiles = np.array([-normal.inv_cdf(float(tail*(1-t))) for t in u])
            split = tail * float(v @ np.exp(-a*quantiles))
            rows.append({"nodes": m, "threshold": z, "truth": truth,
                         "gh_relative_error": abs(unsplit-truth)/truth,
                         "split_relative_error": abs(split-truth)/truth,
                         "smooth_gh_relative_error": abs(smooth-math.exp(a*a/2))/math.exp(a*a/2)})
    report = {"model": "E[exp(-0.7 X) 1(X > z)], X ~ N(0,1)", "rows": rows}
    assert max(r["smooth_gh_relative_error"] for r in rows if r["nodes"] == 16) < 1e-13
    assert max(r["split_relative_error"] for r in rows if r["nodes"] == 128) < 1e-4
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
