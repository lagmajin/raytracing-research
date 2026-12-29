"""Offline held-out timing audit. No correction of reported GPU durations."""
import json
from pathlib import Path

import numpy as np


def errors(row):
    # Two opposite orders per block. Hide the current candidate, but allow
    # the current baseline as an optimistic proxy for a separate load probe.
    a = np.asarray(row["reference_ms"][2:]).reshape(-1, 2).mean(axis=1)
    b = np.asarray(row["batch_ms"][2:-1]).reshape(-1, 2).mean(axis=1)
    prev = b[:-1]
    estimates = (prev, prev + (a[1:] - a[:-1]), prev * (a[1:] / a[:-1]))
    # Expanding history up to three completed blocks, never the target.
    ratio = b[:-1] / a[:-1]
    robust = np.array([np.median(ratio[max(0, i-3):i]) for i in range(1, len(a))])
    return np.abs(np.stack((*estimates, robust * a[1:])) - b[1:])


if __name__ == "__main__":
    root = Path("docs/measurements")
    samples = []
    for mode in ("direct", "warp", "warp-2048"):
        data = json.loads((root / f"room-tiles-{mode}.json").read_text())
        for room, views in data.items():
            assert all(v["match"] for v in views)
            samples.append(errors(views[0]))
    e = np.concatenate(samples, axis=1)
    print("blocks", e.shape[1], "MAE ms (previous, additive, scale, median ratio)", e.mean(axis=1))
