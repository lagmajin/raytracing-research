"""Recompute shifted-ray overlap and timing diagnostics from resident pairs."""
import json
from pathlib import Path

import numpy as np


def coverage(step, frames, width=3840, height=2160):
    counts = []
    for f in range(frames):
        dx, dy = (float(np.float32(s) * np.float32(f)) for s in step)
        if dx.is_integer() and dy.is_integer():
            counts.append(max(0, width-abs(int(dx))) * max(0, height-abs(int(dy))))
        else:
            counts.append(0)
    return counts


def lag1(x):
    if min(np.std(x[:-1]), np.std(x[1:])) == 0:
        return None
    return float(np.corrcoef(x[:-1], x[1:])[0, 1])


def diagnostics(row):
    # Odd batches are reference first. Skip two full pairs, no winsorizing.
    a = np.asarray(row['reference_ms'][2:])
    b = np.asarray(row['batch_ms'][2:-1])
    if len(a) != len(b) or len(a) < 4 or not np.all((a > 0) & (b > 0)):
        raise ValueError('invalid timing series')
    counts = coverage(row['step'], row['repeats'])
    # Equal work per pair: ratio of totals, not average of ratios.
    orders = [float(b[i::2].sum() / a[i::2].sum()) for i in range(2)]
    return dict(room=row['room'], step=row['step'], eligible_pixels=counts,
                eligible_fraction=sum(counts)/(len(counts)*3840*2160),
                ratio_of_totals=float(b.sum()/a.sum()), order_ratios=orders,
                lag1_difference=lag1(a-b), p95_batch_mean_ms=float(np.percentile(b, 95)),
                clears_gate=bool(row['baseline_hash'] == row['sha256'] and max(orders) < .98))


if __name__ == '__main__':
    assert coverage((1, -1), 3, 4, 3) == [12, 6, 2]
    assert coverage((.5, -1), 3, 4, 3) == [12, 0, 3]
    assert coverage((-4, 0), 2, 4, 3) == [12, 0]
    folder = Path('docs/measurements')
    rows = json.loads((folder/'room-film.json').read_text())
    if len(rows) != 6 or len({r['sha256'] for r in rows}) != 6:
        raise ValueError('expected six distinct shifted outputs')
    report = [diagnostics(r) for r in rows]
    (folder/'room-film-review.json').write_text(json.dumps(report, indent=2)+'\n', newline='\n')
    for r in report:
        print(r['room'],r['step'],r['eligible_fraction'],r['order_ratios'],r['lag1_difference'],r['clears_gate'])
