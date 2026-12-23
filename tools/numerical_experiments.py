"""Deterministic CPU research probes for Haar, low rank and mixed precision."""
import argparse
import json
import math
from pathlib import Path
import warnings

import numpy as np


def haar2(image, inverse=False):
    a = np.array(image, dtype=np.float64, copy=True)
    n = a.shape[0]
    if a.shape != (n, n) or n < 1 or n & (n - 1):
        raise ValueError("Haar input must be a square power-of-two array")
    sizes = [2 ** k for k in range(1, n.bit_length())]
    if not inverse:
        sizes.reverse()
    for size in sizes:
        h = size // 2
        block = a[:size, :size].copy()
        if inverse:
            tmp = np.empty_like(block)
            tmp[::2] = (block[:h] + block[h:]) / math.sqrt(2)
            tmp[1::2] = (block[:h] - block[h:]) / math.sqrt(2)
            block[:, ::2] = (tmp[:, :h] + tmp[:, h:]) / math.sqrt(2)
            block[:, 1::2] = (tmp[:, :h] - tmp[:, h:]) / math.sqrt(2)
        else:
            tmp = np.empty_like(block)
            tmp[:, :h] = (block[:, ::2] + block[:, 1::2]) / math.sqrt(2)
            tmp[:, h:] = (block[:, ::2] - block[:, 1::2]) / math.sqrt(2)
            block[:h] = (tmp[::2] + tmp[1::2]) / math.sqrt(2)
            block[h:] = (tmp[::2] - tmp[1::2]) / math.sqrt(2)
        a[:size, :size] = block
    return a


def field(x, y, edge):
    return np.exp(-4*x-2*y) * np.where(edge & (x+y >= 1), 0.1, 1.0)


def integral(edge):
    full = (1-math.exp(-4))/4 * (1-math.exp(-2))/2
    triangle = ((1-math.exp(-4))/4 - math.exp(-2)*(1-math.exp(-2))/2)/2
    return 0.1*full + 0.9*triangle if edge else full


def control_variate(edge, m, n, trials):
    # The control is a piecewise-constant midpoint grid, whose integral is exact.
    centers = (np.arange(m)+0.5)/m
    grid = field(centers[None, :], centers[:, None], edge)
    mu = float(grid.mean())
    rng = np.random.default_rng(20261223)
    samples = rng.random((trials, n, 2))
    x, y = samples[:, :, 0], samples[:, :, 1]
    f = field(x, y, edge)
    g = grid[np.minimum((y*m).astype(int), m-1), np.minimum((x*m).astype(int), m-1)]
    cv = mu + (f-g).mean(axis=1)
    # Include the grid's m*m evaluations in the cost of each independent estimate.
    naive = field(rng.random((trials, n+m*m)), rng.random((trials, n+m*m)), edge).mean(axis=1)
    truth = integral(edge)
    mse = lambda v: float(np.mean((v-truth)**2))
    return {"truth": truth, "grid_only_bias": mu-truth, "evaluations_each": n+m*m,
            "cv_mse": mse(cv), "naive_mse": mse(naive),
            "mse_ratio": mse(cv)/mse(naive), "cv_mean_error": float(cv.mean()-truth),
            "naive_mean_error": float(naive.mean()-truth)}


def antithetic(trials):
    rng = np.random.default_rng(138)
    n = 1024
    u = rng.random((trials, n))
    v = rng.random((trials, 2*n))
    results = {}
    for name, f in (("exp", np.exp), ("cos", lambda x: np.cos(2*np.pi*x))):
        paired = ((f(u)+f(1-u))/2).mean(axis=1)
        independent = f(v).mean(axis=1)
        results[name] = {"evaluations_each": 2*n, "paired_variance": float(paired.var(ddof=1)),
                         "independent_variance": float(independent.var(ddof=1)),
                         "variance_ratio": float(paired.var(ddof=1)/independent.var(ddof=1))}
    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--output", default="out/numerical.json")
    p.add_argument("--trials", type=int, default=200)
    args = p.parse_args()
    if args.trials < 2:
        p.error("at least two trials are required")
    size = 128
    t = (np.arange(size)+0.5)/size
    report = {"seed": 20261223, "trials": args.trials, "fields": {}, "antithetic": antithetic(args.trials)}
    for edge in (False, True):
        name = "visibility_edge" if edge else "smooth"
        image = field(t[None, :], t[:, None], edge)
        coeff = haar2(image)
        np.testing.assert_allclose(haar2(coeff, True), image, atol=1e-13)
        np.testing.assert_allclose(np.sum(coeff**2), np.sum(image**2), rtol=1e-13)
        order = np.argsort(np.abs(coeff).ravel())[::-1]
        wavelets = []
        for k in (64, 256, 1024, 4096):
            sparse = np.zeros_like(coeff)
            sparse.flat[order[:k]] = coeff.flat[order[:k]]
            recovered = haar2(sparse, True)
            err = float(np.linalg.norm(image-recovered))
            discarded = float(np.linalg.norm((coeff-sparse).ravel()))
            np.testing.assert_allclose(err, discarded, rtol=1e-12)
            wavelets.append({"kept": k, "l2_error": err, "discarded_l2": discarded,
                             "mean_error": float(recovered.mean()-image.mean())})
        u, singular, vh = np.linalg.svd(image, full_matrices=False)
        lowrank = []
        for rank in (1, 2, 4, 8, 16):
            approx = (u[:, :rank]*singular[:rank]) @ vh[:rank]
            err = float(np.linalg.norm(image-approx))
            tail = float(np.linalg.norm(singular[rank:]))
            np.testing.assert_allclose(err, tail, atol=1e-12, rtol=1e-10)
            lowrank.append({"rank": rank, "parameters": rank*(2*size+1),
                            "relative_frobenius": err/float(np.linalg.norm(image)),
                            "mean_error": float(approx.mean()-image.mean())})
        report["fields"][name] = {"haar": wavelets, "svd": lowrank,
                                  "control_variate": control_variate(edge, 16, 1024, args.trials)}
    # Alternating large terms expose input quantization and accumulation separately.
    i = np.arange(20000)
    x = np.where(i % 2 == 0, 10000.1, -10000.0).astype(np.float64)
    truth = math.fsum(map(float, x))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        half = x.astype(np.float16)
        half_sum = float(np.sum(half, dtype=np.float16))
        float_sum = float(np.sum(half, dtype=np.float32))
        double_sum = float(np.sum(half, dtype=np.float64))
        extremes = np.array([1e-9, 1e-5, 1, 65504, 1e5]).astype(np.float16)
    report["precision"] = {"reference_fsum": truth, "fp16_sum": half_sum if math.isfinite(half_sum) else str(half_sum),
                           "fp16_input_fp32_sum": float_sum, "fp16_input_fp64_sum": double_sum,
                           "input_quantization_l1_bound": float(np.abs(x-half.astype(np.float64)).sum()),
                           "fp32_input_fp64_sum": float(x.astype(np.float32).sum(dtype=np.float64)),
                           "fp16_range_probe": [float(v) if np.isfinite(v) else str(v) for v in extremes]}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False), encoding="utf-8")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
