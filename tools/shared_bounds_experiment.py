"""Synthetic grazing-ray test of shared-exponent and floating-point bounds."""
import argparse
import json
from pathlib import Path

import numpy as np


def floating_bounds(bounds, dtype, outward):
    # Fall back for the whole box when the selected format cannot represent it.
    fallback = np.max(np.abs(bounds), axis=(1, 2)) > np.finfo(dtype).max
    safe = bounds.copy()
    safe[fallback] = 0
    with np.errstate(under="ignore"):
        packed = safe.astype(dtype)
        if outward:
            for side, direction in ((0, -np.inf), (1, np.inf)):
                inward = (packed[:, side] > safe[:, side] if side == 0
                          else packed[:, side] < safe[:, side])
                next_value = np.nextafter(packed[:, side], dtype(direction))
                packed[:, side] = np.where(inward, next_value, packed[:, side])
    result = packed.astype(np.float64)
    if np.any(fallback):
        if dtype == np.float32:
            raise ValueError("Bounds exceed the FP32 fallback range")
        result[fallback], _ = floating_bounds(bounds[fallback], np.float32, outward)
    return result, int(fallback.sum())


def shared_steps(bounds):
    magnitude = np.max(np.abs(bounds), axis=(1, 2))
    _, exponent = np.frexp(magnitude)
    step = np.ldexp(np.ones_like(magnitude), exponent - 30)
    # Outward rounding can require one extra magnitude bit near a power of two.
    return np.where(magnitude > (2**30 - 1) * step, 2 * step, step)


def shared_bounds(bounds, outward):
    # One exponent per box, with 30 magnitude bits and a sign.
    step = shared_steps(bounds)[:, None, None]
    scaled = bounds / step
    if outward:
        quantized = np.stack((np.floor(scaled[:, 0]), np.ceil(scaled[:, 1])), axis=1)
    else:
        quantized = np.rint(scaled)
    assert np.max(np.abs(quantized)) <= 2**30 - 1
    return quantized * step, 0


def hits(bounds, origins):
    # Rays travel along +z. Parallel x/y slabs can be tested without division.
    return (np.all(origins[:, :2] >= bounds[:, 0, :2], axis=1)
            & np.all(origins[:, :2] <= bounds[:, 1, :2], axis=1)
            & (origins[:, 2] <= bounds[:, 1, 2]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, default=Path("out/shared-bounds.json"))
    args = parser.parse_args()
    edge = np.array([[[-np.nextafter(1.0, 0.0), 0, 0],
                      [np.nextafter(1.0, 0.0), 0, 0]]])
    decoded, _ = shared_bounds(edge, True)
    assert np.all(decoded[:, 0] <= edge[:, 0]) and np.all(decoded[:, 1] >= edge[:, 1])
    rng = np.random.default_rng(91231)
    rows = []
    for world_scale in (1, 1000, 1000000):
        n = 12000
        centers = rng.uniform(-world_scale, world_scale, (n, 3))
        widths = 10 ** rng.uniform(-2, 1, (n, 3))
        bounds = np.stack((centers - widths / 2, centers + widths / 2), axis=1)
        step = shared_steps(bounds)
        face = rng.integers(0, 2, n)
        offset = rng.uniform(-1.25, 1.25, n) * step
        for workload in ("grazing", "broad"):
            origins = centers.copy()
            if workload == "grazing":
                origins[:, 0] = np.where(face == 0, bounds[:, 0, 0] + offset,
                                         bounds[:, 1, 0] - offset)
            else:
                origins[:, 0] = centers[:, 0] + rng.uniform(-1, 1, n) * widths[:, 0]
            origins[:, 2] = bounds[:, 0, 2] - 1
            truth = hits(bounds, origins)
            row = {"world_scale": world_scale, "workload": workload,
                   "rays": n, "reference_hits": int(truth.sum()), "methods": {}}
            methods = {
                "fp16_nearest": floating_bounds(bounds, np.float16, False),
                "fp16_outward": floating_bounds(bounds, np.float16, True),
                "fp32_nearest": floating_bounds(bounds, np.float32, False),
                "fp32_outward": floating_bounds(bounds, np.float32, True),
                "shared30_nearest": shared_bounds(bounds, False),
                "shared30_outward": shared_bounds(bounds, True),
            }
            for name, (decoded, fallback) in methods.items():
                found = hits(decoded, origins)
                misses = int(np.sum(truth & ~found))
                extras = int(np.sum(~truth & found))
                if name.endswith("outward"):
                    assert misses == 0, (name, world_scale, misses)
                    assert np.all(decoded[:, 0] <= bounds[:, 0])
                    assert np.all(decoded[:, 1] >= bounds[:, 1])
                row["methods"][name] = {"false_negatives": misses,
                                       "false_positives": extras,
                                       "fallback_boxes": fallback}
            rows.append(row)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    for row in rows:
        print(row["world_scale"], row["workload"], row["methods"])


if __name__ == "__main__":
    main()
