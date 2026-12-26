"""CPU reference experiment for conservative visibility of segment bundles."""
import argparse
import json
import time
from pathlib import Path

import numpy as np


def hit(a, b, low, high):
    """Closed segment against a closed axis-aligned box, with parallel axes."""
    lo, hi = 0.0, 1.0
    for k in range(3):
        d = b[k] - a[k]
        if d == 0:
            if a[k] < low[k] or a[k] > high[k]:
                return False
        else:
            t0, t1 = (low[k]-a[k])/d, (high[k]-a[k])/d
            lo, hi = max(lo, min(t0, t1)), min(hi, max(t0, t1))
            if lo > hi:
                return False
    return True


def classify(origins, ends, boxes, leaf=8, ordering="origin"):
    """An enclosing AABB can certify clear only; uncertain bundles split."""
    visible = np.ones(len(origins), dtype=bool)
    counts = dict(bundle_boxes=0, leaf_boxes=0, certified=0, splits=0)
    def visit(ids, candidates):
        points = np.concatenate((origins[ids], ends[ids]))
        low = np.nextafter(points.min(axis=0), -np.inf)
        high = np.nextafter(points.max(axis=0), np.inf)
        possible = []
        for l, h in candidates:
            counts["bundle_boxes"] += 1
            if np.all(low <= h) and np.all(l <= high):
                possible.append((l, h))
        if not possible:
            counts["certified"] += len(ids)
            return
        if len(ids) <= leaf:
            for i in ids:
                for l, h in possible:
                    counts["leaf_boxes"] += 1
                    if hit(origins[i], ends[i], l, h):
                        visible[i] = False
                        break
            return
        counts["splits"] += 1
        mid = len(ids)//2
        if ordering == "endpoints":
            features = np.concatenate((origins[ids, :2], ends[ids, :2]), axis=1)
            axis = np.argmax(np.ptp(features, axis=0))
            ids = ids[np.argsort(features[:, axis], kind="stable")]
        visit(ids[:mid], possible)
        visit(ids[mid:], possible)
    visit(np.arange(len(origins)), boxes)
    return visible, counts


def run(seed, n, box_count, ordering):
    rng = np.random.default_rng(seed)
    origins = np.column_stack((rng.uniform(-1, 1, (n, 2)), np.zeros(n)))
    ends = np.column_stack((rng.uniform(-1, 1, (n, 2)), np.ones(n)*4))
    order = np.argsort(origins[:, 0], kind="stable")
    origins, ends = origins[order], ends[order]
    centers = rng.uniform([-1.5, -1.5, .2], [1.5, 1.5, 3.8], (box_count, 3))
    boxes = [(c-.12, c+.12) for c in centers]
    start = time.perf_counter()
    reference = np.ones(n, dtype=bool)
    tests = 0
    for i in range(n):
        for low, high in boxes:
            tests += 1
            if hit(origins[i], ends[i], low, high):
                reference[i] = False
                break
    baseline_ms = (time.perf_counter()-start)*1000
    start = time.perf_counter()
    actual, counts = classify(origins, ends, boxes, ordering=ordering)
    bundle_ms = (time.perf_counter()-start)*1000
    assert np.array_equal(actual, reference)
    return dict(seed=seed, boxes=box_count, rays=n, ordering=ordering, baseline_tests=tests,
                baseline_ms=baseline_ms, bundle_ms=bundle_ms, **counts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("out/beam-probe.json"))
    parser.add_argument("--rays", type=int, default=1024)
    args = parser.parse_args()
    # Degenerate, tangent, boundary, and zero-length closed segments.
    box = (np.array([0., 0., 0.]), np.array([1., 1., 1.]))
    for a, b, expected in [([-1, 0, 0], [2, 0, 0], True),
                           ([-1, 2, 0], [2, 2, 0], False),
                           ([0, 0, 0], [0, 0, 0], True),
                           ([2, 0, 0], [2, 0, 0], False)]:
        assert hit(a, b, *box) == expected
    rows = [run(seed, args.rays, count, ordering) for ordering in ("origin", "endpoints") for count in (0, 2, 16, 64)
            for seed in (101, 211, 307, 401, 503)]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, indent=2)+"\n", encoding="utf-8")
    for ordering in ("origin", "endpoints"):
      for count in (0, 2, 16, 64):
        group = [r for r in rows if r["boxes"] == count and r["ordering"] == ordering]
        print(ordering, count, "certified", np.median([r["certified"] for r in group]),
              "baseline tests", np.median([r["baseline_tests"] for r in group]),
              "bundle/leaf tests", np.median([r["bundle_boxes"] for r in group]),
              np.median([r["leaf_boxes"] for r in group]),
              "ms", round(np.median([r["baseline_ms"] for r in group]), 3),
              round(np.median([r["bundle_ms"] for r in group]), 3))


if __name__ == "__main__":
    main()
