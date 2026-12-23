"""Hutchinson estimates of a synthetic diffuse transport feedback trace."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import time

# Keep the CPU comparison reproducible when a BLAS implementation honors these.
for variable in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np


def timed(function, repeats=7):
    function()
    values = []
    for _ in range(repeats):
        start = time.perf_counter()
        function()
        values.append((time.perf_counter() - start) * 1000)
    return statistics.median(values)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=Path("out/transport-trace.json"))
    args = parser.parse_args()
    rng = np.random.default_rng(641)
    n, trials, max_probes = 96, 400, 64
    start = time.perf_counter()
    points = rng.random((n, 3))
    distance = np.linalg.norm(points[:, None, :] - points[None, :, :], axis=2)
    kernel = np.exp(-distance / 0.4) / (distance + 0.2)**2
    np.fill_diagonal(kernel, 0)
    k = 0.75 * kernel / kernel.sum(axis=1).max()
    matrix = np.eye(n) - k
    setup_ms = (time.perf_counter() - start) * 1000
    assert np.allclose(k, k.T) and np.max(k.sum(axis=1)) <= 0.75 + 1e-14
    # A represents all bounces. K has zero diagonal, so tr(A-K) = tr(A).
    a = k @ np.linalg.solve(matrix, np.eye(n))
    residual = a - k
    exact = float(np.trace(a))
    assert abs(np.trace(residual) - exact) < 1e-12 and exact > 0
    report = {"n": n, "trials": trials, "setup_ms": setup_ms, "trace": exact,
              "probes": {}, "timing_ms": {}}
    for distribution in ("rademacher", "gaussian"):
        if distribution == "rademacher":
            z = (2 * rng.integers(0, 2, (n, trials * max_probes), dtype=np.int8) - 1).astype(float)
        else:
            z = rng.standard_normal((n, trials * max_probes))
        report["probes"][distribution] = {}
        for name, operator in (("all", a), ("known_first_bounce", residual)):
            samples = np.sum(z * (operator @ z), axis=0).reshape(trials, max_probes)
            variance = 2 * float(np.sum(operator**2))
            if distribution == "rademacher":
                variance -= 2 * float(np.sum(np.diag(operator)**2))
            rows = {}
            for m in (8, 32, 64):
                estimates = samples[:, :m].mean(axis=1)
                empirical = float(np.mean((estimates - exact)**2))
                predicted = variance / m
                assert 0.65 < empirical / predicted < 1.4
                rows[str(m)] = {"predicted_mse": predicted, "mc_mse": empirical,
                                "relative_rmse": float(np.sqrt(empirical) / exact)}
            report["probes"][distribution][name] = rows
        del z
    # Both estimates solve the same system. The control variate adds one matmul.
    z = rng.choice([-1.0, 1.0], size=(n, 32))
    work = {
        "exact_dense": lambda: np.sum(k * np.linalg.solve(matrix, k).T),
        "all_32": lambda: np.sum(z * (k @ np.linalg.solve(matrix, z))) / 32,
        "known_first_bounce_32": lambda: np.sum(z * (k @ np.linalg.solve(matrix, k @ z))) / 32,
    }
    order = list(work)
    random.Random(12).shuffle(order)
    for name in order:
        report["timing_ms"][name] = timed(work[name])
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"trace": exact, "timing_ms": report["timing_ms"],
                      "rademacher_32": {name: rows["32"] for name, rows in
                                        report["probes"]["rademacher"].items()}}, indent=2))


if __name__ == "__main__":
    main()
