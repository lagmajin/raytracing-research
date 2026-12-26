"""Audit the reuse of reduced quadrature rules for known and previously unseen reflectances."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from spectral_data import load_data
from spectral_metrics import difference
from spectral_reduction import products, reuse_bounds
from spectral_scene import inputs, positive_rule


def worst_case(delta):
    """Sharp per-channel maximum of |rho @ delta| for arbitrary 0 <= rho <= 1."""
    return .5 * (np.abs(delta).sum(axis=0) + abs(delta.sum(axis=0)))


def local_bounds(delta, approximation, residual, block):
    """Enclose the signed weighted residual from blockwise minima and maxima.

    Input spectra and weights live on one discrete grid. This real-arithmetic
    enclosure does not account for interpolation, measurement or rounding error.
    """
    if block < 1 or delta.shape[0] != residual.shape[-1] or approximation.shape != residual.shape:
        raise ValueError("invalid block size or incompatible spectral grids")
    starts = np.arange(0, len(delta), block)
    lo = np.minimum.reduceat(residual, starts, axis=-1)
    hi = np.maximum.reduceat(residual, starts, axis=-1)
    signed = np.add.reduceat(delta, starts, axis=0)
    variation = np.add.reduceat(np.abs(delta), starts, axis=0)
    center = approximation @ delta + .5*(hi+lo) @ signed
    return np.abs(center) + .5*(hi-lo) @ variation


def evaluate(weights, rho, order, tests, fit, threshold):
    ids, reduced, mismatch = fit
    delta = weights.copy()
    delta[ids] -= reduced
    basis = np.vstack([np.ones(len(weights)), *[products(rho, i) for i in range(1, order+1)]])
    projection = np.linalg.lstsq(basis.T, tests.T, rcond=None)[0].T @ basis
    residual = tests - projection
    target, actual = tests @ weights, tests[:, ids] @ reduced
    errors = np.abs(target-actual)
    exact = worst_case(delta)
    if np.any(errors > exact+1.e-12):
        raise AssertionError("unknown-material envelope violated")
    bounds = {"global": reuse_bounds(weights, rho, ids, reduced, order, tests)}
    for block in (32, 16, 8, 4, 2, 1):
        b = local_bounds(delta, projection, residual, block)
        if np.any(b > list(bounds.values())[-1] + 1.e-12):
            raise AssertionError("nested intervals must not loosen the range bound")
        bounds[str(block)] = b
    if not np.allclose(bounds["1"], errors, rtol=0, atol=1.e-12):
        raise AssertionError("singletons must recover the actual absolute error")
    summary = {}
    for label, bound in bounds.items():
        if not np.isfinite(bound).all() or np.any(bound+1.e-12 < errors):
            raise AssertionError("local range bound violated")
        summary[label] = {"wc9": float(bound[0].max()),
                          "peaks_passing": int(np.sum(bound[1:].max(axis=1) <= threshold))}
    per_degree = []
    for degree in range(1, 6):
        known = products(rho, degree)
        integral = known @ weights
        discrepancy = np.abs(known @ delta)
        if np.any((integral == 0) & (discrepancy > 1.e-14)):
            raise AssertionError("lost support in known products")
        per_degree.append({"degree": degree, "products": len(known),
                           "max_abs": float(discrepancy.max()),
                           "max_relative": float(np.max(np.divide(discrepancy, integral,
                               out=np.zeros_like(discrepancy), where=integral > 0)))})
    return {"nodes": len(ids), "moment_error": mismatch, "unknown_max_xyz": exact.tolist(),
            "wc9_delta_e": float(difference(target[0], actual[0])),
            "worst_peak_delta_e": float(difference(target[1:], actual[1:]).max()),
            "bounds": summary, "known": per_degree}


def audit(folder, threshold=.01, repeats=5):
    meta = json.loads((folder/"inputs.json").read_text(encoding="utf-8"))
    nm, _, _, weights, rho = inputs(folder/"data", meta["family"])
    grid, _, measured = load_data(folder/"data")
    held_out = np.interp(nm, grid, measured["WC9"])
    peaks = .05 + .8*np.exp(-.5*((nm[None, :]-np.arange(400, 701)[:, None])/4)**2)
    tests = np.vstack([held_out, peaks])
    data = {"family": meta["family"], "threshold": threshold, "peaks": len(peaks),
            "repeats": repeats, "lamps": {}}
    for lamp, w in weights.items():
        data["lamps"][lamp] = items = {}
        for order in (1, 2):
            samples = {"qr": [], "svd": []}
            for k in range(repeats+1):
                for method in (["svd", "qr"] if k % 2 else ["qr", "svd"]):
                    start = perf_counter()
                    fit = positive_rule(w, rho, order, method=method)
                    elapsed = (perf_counter()-start)*1000
                    if k == 0:
                        items[method+str(order)] = evaluate(w, rho, order, tests, fit, threshold)
                    else:
                        samples[method].append(elapsed)
            for method, times in samples.items():
                items[method+str(order)].update(median_fit_ms=float(np.median(times)), fit_ms=times)
    (folder/"reuse.json").write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--threshold", type=float, default=.01)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    if not np.isfinite(args.threshold) or args.threshold <= 0 or args.repeats < 1:
        parser.error("positive bound and repeat count required")
    audit(args.out, args.threshold, args.repeats)
