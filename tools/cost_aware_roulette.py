"""Synthetic equal-expected-cost shadow roulette, including an independent pilot."""
import argparse
import json
from pathlib import Path

import numpy as np


def allocate(weight, cost, budget, floor=1e-4):
    """Find q=clip(k*weight, floor, 1) with sum(cost*q)=budget."""
    if np.any(weight <= 0) or np.any(cost <= 0) or not floor * cost.sum() <= budget <= cost.sum():
        raise ValueError("invalid weights, costs or budget")
    lo, hi = 0.0, 1.0
    while np.dot(cost, np.clip(hi * weight, floor, 1)) < budget:
        hi *= 2
    for _ in range(80):
        mid = (lo + hi) / 2
        if np.dot(cost, np.clip(mid * weight, floor, 1)) < budget:
            lo = mid
        else:
            hi = mid
    return np.clip(hi * weight, floor, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=Path("out/cost-aware-roulette.json"))
    args = parser.parse_args()
    rng = np.random.default_rng(7301)
    n, groups, pilot_per_group, repeats = 2000, 8, 32, 2000
    group = rng.integers(0, groups, n)
    visibility = np.array([0.01, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8, 0.95])
    a = visibility[group]
    bound = rng.lognormal(np.log(0.05), 1.0, n)
    cost = rng.lognormal(0, 0.6, n)
    budget = 0.35 * cost.sum()
    # Independent Bernoulli pilot, with one pseudo-hit and one pseudo-miss.
    hits = rng.binomial(pilot_per_group, visibility)
    estimated = (hits + 1) / (pilot_per_group + 2)
    pilot_cost = pilot_per_group * sum(float(cost[group == g].mean()) for g in range(groups))
    policies = {
        "uniform": (allocate(np.ones(n), cost, budget), 0.0),
        "bound": (allocate(bound, cost, budget), 0.0),
        "bound_over_sqrt_cost": (allocate(bound / np.sqrt(cost), cost, budget), 0.0),
        "known_visibility": (allocate(bound * np.sqrt(a / cost), cost, budget), 0.0),
        "pilot_visibility": (allocate(bound * np.sqrt(estimated[group] / cost), cost,
                                      budget - pilot_cost), pilot_cost),
    }
    report = {"seed": 7301, "candidates": n, "repeats": repeats, "cost_budget": float(budget),
              "pilot_cost": float(pilot_cost), "policies": {}}
    errors = {key: [] for key in policies}
    for _ in range(repeats // 50):
        visible = rng.random((50, n)) < a
        for key, (q, _) in policies.items():
            traced = rng.random((50, n)) < q
            errors[key].extend(np.sum(visible * bound * (traced / q - 1), axis=1))
    for key, (q, overhead) in policies.items():
        variance = float(np.sum(a * bound**2 * (1 / q - 1)))
        e = np.asarray(errors[key])
        z = float(e.mean() / np.sqrt(variance / repeats))
        assert abs(z) < 3
        assert abs(float(cost @ q + overhead) - budget) < 1e-8
        report["policies"][key] = {"expected_cost": float(cost @ q + overhead),
                                    "expected_rays": float(q.sum()), "analytic_variance": variance,
                                    "mc_mse": float(np.mean(e**2)), "mean_error_z": z}
    optimum = report["policies"]["known_visibility"]["analytic_variance"]
    assert all(optimum <= r["analytic_variance"] + 1e-12 for r in report["policies"].values())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
