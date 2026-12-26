"""Finite diffuse transport matrix probe for Issue #36."""
import argparse
import json
import time
from pathlib import Path

import numpy as np


def case(seed, n, albedo, local, ranks, wall=False):
    rng = np.random.default_rng(seed)
    x = (np.arange(n) + .5)/n
    # Row-substochastic coupling. The Gaussian term is deliberately difficult
    # for low rank when local is small. It is a synthetic model, not a scene.
    coupling = np.exp(-((x[:, None]-x[None, :])/local)**2)
    if wall:
        # Fully opaque wall: no exchange between the two halves.
        coupling[(x[:, None] < .5) != (x[None, :] < .5)] = 0
    coupling /= coupling.sum(axis=1, keepdims=True)
    k = albedo*coupling
    source = np.exp(-((x-rng.uniform(.2,.4))/.045)**2)
    if wall:
        source[x >= .5] = 0
    start = time.perf_counter()
    truth = np.linalg.solve(np.eye(n)-k, source)
    dense_ms = (time.perf_counter()-start)*1000
    finite = source.copy()
    term = source.copy()
    finite_errors = []
    for _ in range(64):
        term = k@term
        finite += term
        if len(finite_errors)<8:
            finite_errors.append(float(np.linalg.norm(finite-truth)/np.linalg.norm(truth)))
    baseline_errors = finite_errors.copy()
    extra_term = source.copy()
    baseline = source.copy()
    for iteration in range(256):
        extra_term = k@extra_term
        baseline += extra_term
        if iteration >= 8:
            baseline_errors.append(float(np.linalg.norm(baseline-truth)/np.linalg.norm(truth)))
    start = time.perf_counter()
    u, singular, vh = np.linalg.svd(k, full_matrices=False)
    svd_ms = (time.perf_counter()-start)*1000
    rows = []
    for rank in ranks:
        left = u[:, :rank]*singular[:rank]
        right = vh[:rank]
        start = time.perf_counter()
        candidate = source + left@np.linalg.solve(np.eye(rank)-right@left, right@source)
        solve_ms = (time.perf_counter()-start)*1000
        error = np.linalg.norm(candidate-truth)/np.linalg.norm(truth)
        residual = np.linalg.norm(source+k@candidate-candidate)/np.linalg.norm(source)
        corrected = candidate.copy()
        correction_errors = []
        start = time.perf_counter()
        for _ in range(8):
            corrected = source + k@corrected
            correction_errors.append(float(np.linalg.norm(corrected-truth)/np.linalg.norm(truth)))
        correction_ms = (time.perf_counter()-start)*1000
        dark = x>.5
        leak = float(np.max(np.maximum(candidate[dark], 0))) if wall else 0.
        rows.append(dict(rank=rank, relative_error=float(error), residual=float(residual), leak=leak,
                         correction_errors=correction_errors, correction_ms=correction_ms,
                         solve_ms=solve_ms, memory_bytes=(2*n*rank+rank)*8))
    return dict(seed=seed,n=n,albedo=albedo,local=local,wall=wall,dense_ms=dense_ms,svd_ms=svd_ms,
                finite_errors=finite_errors, baseline_errors=baseline_errors,
                finite64_relative=float(np.linalg.norm(finite-truth)/np.linalg.norm(truth)),
                spectral_radius=float(max(abs(np.linalg.eigvals(k)))), methods=rows)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=Path("out/lowrank-transport.json"))
    args = p.parse_args()
    rows = [case(seed,128,albedo,local,[2,4,8,16,32],wall)
            for seed in (101,211,307) for albedo in (.7,.95)
            for local in (.08,.4) for wall in (False,True)]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for row in rows[:8]:
        print("albedo",row["albedo"],"width",row["local"],"wall",row["wall"],"rho",round(row["spectral_radius"],4),
              "dense/svd ms",round(row["dense_ms"],3),round(row["svd_ms"],3),
              "rank errors",[round(x["relative_error"],6) for x in row["methods"]])


if __name__ == "__main__":
    main()
