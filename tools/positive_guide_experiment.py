"""Check finite-precision support of zero-start Jacobi importance fields."""
import argparse
import json
from pathlib import Path

import numpy as np


def build_grid(n):
    y, x = np.indices((n, n))
    survival = 0.65 + 0.25 * (y + 0.5) / n
    survival[:, n * 5 // 8] *= 0.15
    weight = survival / 4
    source = np.zeros((n, n))
    source[:, -1] = weight[:, -1]
    valid = np.ones((n, n, 4), dtype=bool)
    valid[:, 0, 0] = False
    valid[0, :, 2] = False
    valid[-1, :, 3] = False
    return weight, source, valid


def step(field, weight, source):
    result = source.copy()
    result[:, 1:] += weight[:, 1:] * field[:, :-1]
    result[:, :-1] += weight[:, :-1] * field[:, 1:]
    result[1:, :] += weight[1:, :] * field[:-1, :]
    result[:-1, :] += weight[:-1, :] * field[1:, :]
    return result


def probabilities(field, valid):
    values = np.zeros(valid.shape)
    values[:, 1:, 0] = field[:, :-1]
    values[:, :-1, 1] = field[:, 1:]
    values[:, -1, 1] = 1.0  # Right exit has unit payoff.
    values[1:, :, 2] = field[:-1, :]
    values[:-1, :, 3] = field[1:, :]
    total = values.sum(axis=2, keepdims=True)
    base = valid / valid.sum(axis=2, keepdims=True)
    return np.divide(values, total, out=base.copy(), where=total > 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=Path("out/positive-guide.json"))
    args = parser.parse_args()
    rows = []
    for n in (32, 64):
        weight, source, valid = build_grid(n)
        field = np.zeros_like(source)
        snapshots = {}
        selected = {n - 1, n, n + 31, n + 112, n + 194}
        for m in range(1, n + 195):
            field = step(field, weight, source)
            if m in selected:
                snapshots[m] = field.copy()
        assert np.any(snapshots[n - 1] == 0) and np.all(snapshots[n] > 0)
        reference = field.copy()
        for _ in range(700):
            reference = step(reference, weight, source)
        for m in sorted(snapshots):
            f = snapshots[m]
            row = {"size": n, "iterations": m,
                   "max_abs_error": float(np.max(np.abs(reference - f))),
                   "min_field": float(f.min()), "formats": {}}
            for dtype in (np.float64, np.float32, np.float16):
                with np.errstate(under="ignore"):
                    stored = f.astype(dtype).astype(np.float64)
                q = probabilities(stored, valid)
                missed = int(np.sum(valid & (q == 0)))
                base = valid / valid.sum(axis=2, keepdims=True)
                mixed = 0.99 * q + 0.01 * base
                assert np.all(mixed[valid] > 0)
                if m >= n and dtype == np.float64:
                    assert missed == 0
                row["formats"][np.dtype(dtype).name] = {
                    "zero_field_nodes": int(np.sum(stored == 0)),
                    "unsupported_transitions": missed,
                    "mixture_min_q": float(mixed[valid].min())}
            rows.append(row)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(row)


if __name__ == "__main__":
    main()
