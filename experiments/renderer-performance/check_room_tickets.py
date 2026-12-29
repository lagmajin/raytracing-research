"""Check ticket coverage and compare long resident runs without clipping stalls."""
import json
from pathlib import Path
import numpy as np


def coverage(columns, rows, workers):
    count = columns * rows
    seed = min(8, count // workers) * workers
    ids = np.arange(count)
    pairs = np.arange(0, count, 2)[:, None] + np.arange(2)
    np.testing.assert_array_equal(pairs[pairs < count], ids)
    for cluster in (True, False):
        q = ids
        if cluster:
            static = np.arange(workers)[:, None] + workers * np.arange(seed // workers)
            q = np.concatenate((static.ravel(), ids[seed:]))
        if cluster and (columns | rows) & 3 == 0:
            y, x = divmod(q // 16, columns // 4)
            x, y = x * 4 + q % 4, y * 4 + q // 4 % 4
        else:
            strip, local = divmod(q, 32 * rows)
            left = 32 * strip
            y, x = np.divmod(local, np.minimum(32, columns - left))
            x += left
        np.testing.assert_array_equal(np.sort(y * columns + x), ids)


def audit(path):
    for room, runs in json.loads(path.read_text()).items():
        times = np.array([r["raw_ms"] for r in runs])[:, 12:]
        assert (times > 0).all() and times.shape[1] % 6 == 0
        print(path.stem, room, times.size, "mean/fps/p95/max/within",
              round(times.mean(), 4), round(1000 / times.mean(), 2),
              round(np.percentile(times, 95), 4), times.max(), (times <= 5).sum())
        for run, i in np.argwhere(times > 10):
            pose = i % 6
            other = np.delete(times[run, pose::6], i // 6)
            print("run/raw index/pose/ms/other range", run, i + 12, pose,
                  times[run, i], other.min(), other.max())


def history():
    # Baseline available, hide current candidate until after selection.
    totals = np.zeros((3, 3))
    n = 0
    for mode in ("cluster", "duo"):
        path = Path(f"docs/measurements/room-tiles-{mode}-2048.json")
        for views in json.loads(path.read_text()).values():
            assert len(views) == 6 and all(v["match"] for v in views)
            a = np.array(views[0]["reference_ms"][2:]).reshape(-1, 2).mean(axis=1)
            b = np.array(views[0]["batch_ms"][2:-1]).reshape(-1, 2).mean(axis=1)
            for i in range(5, len(a)):
                for k, window in enumerate((1, 3, 5)):
                    sample = slice(i-window, i)
                    estimate = a[i] * np.median(b[sample] / a[sample])
                    chosen = b[i] if estimate < a[i] else a[i]
                    best = min(a[i], b[i])
                    totals[k] += (abs(estimate - b[i]), chosen > best, chosen > 1.05 * best)
                n += 1
    print("history blocks", n, "MAE, wrong, >5% (1/3/5)")
    totals[:, 0] /= n
    print(totals)


if __name__ == "__main__":
    history()
    for dims in [(480, 540), (1, 1), (33, 7), (68, 20), (481, 541)]:
        for workers in (64, 2048, 8192):
            coverage(*dims, workers)
    for suffix in ("warp-2048", "warp-2048-4runs", "duo-2048-4runs"):
        audit(Path(f"docs/measurements/room-tile-frames-{suffix}.json"))
