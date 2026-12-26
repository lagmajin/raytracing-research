"""Check wavelength approximations before mixing them with path-tracing noise."""
import argparse
from itertools import combinations_with_replacement
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from spectral_data import load_data
from spectral_metrics import difference
from spectral_scene import inputs, rules, lamp_components, positive_rule


def products(rho, count):
    return np.stack([rho[:, ids].prod(axis=1)
                     for ids in combinations_with_replacement(range(rho.shape[1]), count)])


def reuse_bounds(weights, rho, nodes, sparse, order, tests):
    """Absolute XYZ bounds for new spectra on the same finite grid.

    A positive rule averages the residual of a projection within its range.
    Include the actual low-order moment mismatch, not just the exact-arithmetic
    span argument. This diagnoses table reuse and does not enclose FP roundoff.
    """
    basis = np.vstack([np.ones(len(rho))] + [products(rho, d) for d in range(1, order+1)])
    coefficients = np.linalg.lstsq(basis.T, tests.T, rcond=None)[0].T
    residual = tests - coefficients @ basis
    lo, hi = residual.min(axis=1), residual.max(axis=1)
    coefficients[:, 0] += .5*(lo+hi)
    discrepancy = basis @ weights - basis[:, nodes] @ sparse
    return (np.abs(coefficients @ discrepancy) +
            .5*(hi-lo)[:, None]*(weights.sum(axis=0)+sparse.sum(axis=0)))


def audit_rules(nm, weights, rho, held_out):
    # A smooth measured spectrum, then a deliberately narrow synthetic test
    # swept in 1 nm increments. They are not present during rule construction.
    centers = np.arange(400, 701)
    synthetic = .05 + .8*np.exp(-.5*((nm[None, :] - centers[:, None])/4)**2)
    tests = np.vstack((held_out, synthetic))
    target = tests @ weights
    results = {}
    for label, ids, reduced, _ in rules(weights, rho):
        residual = difference(tests[:, ids] @ reduced, target)
        k = int(residual[1:].argmax())
        item = {"samples": len(ids), "wc9_delta_e": float(residual[0]),
                "peak_max_delta_e": float(residual[k+1]), "worst_center_nm": int(centers[k]),
                "peak_median_delta_e": float(np.median(residual[1:])), "max_xyz_by_degree": []}
        if label.startswith("fit"):
            bounds = reuse_bounds(weights, rho, ids, reduced, int(label[-1]), tests)
            actual = np.abs(tests[:, ids] @ reduced - target)
            if np.any(actual > bounds + 1.e-12):
                raise AssertionError("reuse bound violation")
            item["wc9_max_xyz_bound"] = float(bounds[0].max())
            item["wc9_max_xyz_error"] = float(actual[0].max())
            item["peaks_passing_0.01"] = int(np.sum(np.max(bounds[1:], axis=1) <= .01))
        for degree in range(1, 6):
            p = products(rho, degree)
            error = np.abs(p[:, ids] @ reduced - p @ weights).max()
            item["max_xyz_by_degree"].append(float(error))
        results[label] = item
    return results


def first_fit(weights, upper, eps):
    """In wavelength order, omit a row only if all three channels still fit."""
    bound = np.zeros(3)
    omit = np.zeros(len(weights), dtype=bool)
    for j, cost in enumerate(weights * upper[:, None]):
        if np.all(bound + cost <= eps):
            omit[j] = True
            bound += cost
    return omit, bound


def audit_omission(weights, rho, eps=1.e-4):
    # At a fixed number of chromatic interactions, the pointwise maximum
    # bounds every product. Neutral factors <= 1 can be dropped from the bound.
    top = rho.max(axis=1)
    block = np.repeat(np.maximum.reduceat(top, np.arange(0, len(top), 50)), 50)[:len(top)]
    results = []
    for degree in [1, 2, 3, 4, 5]:
        p = products(rho, degree)
        for label, maximum in [("unit", np.ones_like(top)), ("50nm", block), ("point", top)]:
            omitted, bound = first_fit(weights, maximum**degree, eps)
            errors = p[:, omitted] @ weights[omitted]
            if np.any(errors > bound + 1.e-14) or np.any(bound > eps):
                raise AssertionError("unbounded omission")
            results.append({"degree": degree, "products": len(p), "maximum": label,
                            "retained": int((~omitted).sum()), "budget": eps,
                            "max_used": float(bound.max()), "max_error": float(errors.max())})
    return results


def allocation(variance, budget):
    # Equal cost per evaluation. Each next draw goes to the largest decrease
    # V/n - V/(n+1). At least one draw per component, even for a zero pilot.
    variance = np.asarray(variance)
    if (not variance.ndim or not variance.shape[-1] or budget < variance.shape[-1]
            or not np.all(np.isfinite(variance)) or np.any(variance < 0)):
        raise ValueError("need finite nonnegative variances and one draw per component")
    counts = np.ones(np.shape(variance), dtype=int)
    for _ in range(budget-counts.shape[-1]):
        selected = np.argmax(variance / (counts * (counts+1)), axis=-1)
        counts += (selected[..., None] == np.arange(counts.shape[-1]))
    return counts


def stratification(nm, cmf, source, rho, data, family, budget=64, pilot=4, replicates=256):
    # Compare the exact conditional MSE of production estimates, averaged
    # over independent pilot allocations. Pilot wavelengths are charged and
    # never reused in production.
    rng = np.random.default_rng(39017)
    h = np.ones(len(nm))
    h[[0, -1]] = .5
    lobes, amps = lamp_components(nm, cmf*h[:, None], source, data, family)
    power = (lobes * amps * h[:, None]).T
    energy = power.sum(axis=1)
    pdf = power / energy[:, None]
    global_pdf = power.sum(axis=0) / energy.sum()
    n = len(energy)
    if budget < n*(pilot+1) or pilot < 2:
        raise ValueError("pilot and at least one production sample per component required")
    results = []
    for label, spectrum in {"red":rho[:, 0], "teal":rho[:, 1], "brick":rho[:, 2],
                            "paint":rho[:, 3], "red_teal":rho[:, 0]*rho[:, 1],
                            "five_hits":np.prod(rho, axis=1)*rho[:, 3]}.items():
        signal = cmf * spectrum[:, None]
        total = power.sum(axis=0) @ signal
        draws = energy[:, None, None] * signal[None, :, :]
        means = power @ signal
        v = np.sum(pdf[:, :, None] * ((draws-means[:, None, :])/total)**2, axis=(1, 2))
        base = np.sum(global_pdf[:, None] * (energy.sum()*signal/total-1)**2) / budget
        # Rounding of the power-proportional allocation by largest remainders.
        ideal = budget*energy/energy.sum()
        proportional = np.floor(ideal).astype(int)
        proportional[np.argsort(proportional-ideal)[:budget-proportional.sum()]] += 1
        if proportional.min() == 0:
            raise ValueError("increase budget for a nonzero allocation")
        oracle = allocation(v, budget)
        raw = np.stack([draws[i, rng.choice(len(nm), size=(replicates, pilot), p=pdf[i])]
                        for i in range(n)], axis=1)
        estimated_total = np.maximum(raw.mean(axis=2).sum(axis=1), 1.e-12)
        pilot_v = (raw.var(axis=2, ddof=1)/estimated_total[:, None, :]**2).sum(axis=2)
        chosen = allocation(pilot_v, budget-n*pilot)
        loss = (v/chosen).sum(axis=1)
        results.append({"material": label, "budget": budget, "pilot_total": n*pilot,
                        "replicates": replicates, "full_spd_mse": float(base),
                        "power_mse": float(np.sum(v/proportional)), "power_counts": proportional.tolist(),
                        "oracle_mse": float(np.sum(v/oracle)), "oracle_counts": oracle.tolist(),
                        "pilot_mean_mse": float(loss.mean()), "pilot_median_mse": float(np.median(loss)),
                        "pilot_p95_mse": float(np.quantile(loss, .95)),
                        "pilot_worse_than_power": int(np.sum(loss > np.sum(v/proportional)))})
    return results


def study(directory):
    meta = json.loads((directory / "inputs.json").read_text(encoding="utf-8"))
    data, family = directory/"data", meta["family"]
    nm, cmf, _, weights, rho = inputs(data, family)
    grid, _, measured = load_data(data)
    withheld = np.interp(nm, grid, measured["WC9"])
    results = {}
    for lamp, w in weights.items():
        item = {"rules": audit_rules(nm, w, rho, withheld),
                "omission": audit_omission(w, rho),
                "stratification": stratification(nm, cmf, lamp, rho, data, family)}
        for order in (1, 2):
            times = []
            for _ in range(4):
                start = perf_counter()
                positive_rule(w, rho, order)
                times.append((perf_counter()-start)*1000)
            item["rules"][f"fit{order}"]["fit_ms"] = float(np.median(times[1:]))
        results[lamp] = item
    (directory/"reduction.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    study(parser.parse_args().out)
