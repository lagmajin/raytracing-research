"""Compare roomquery to roompanels on the same GPU. Run from repo root."""
import json
from pathlib import Path

import numpy as np

from room_history import error
from room_shutter import dest, native


def measure(room):
    options = dict(ray_only=True, still=True, panels=True,
                   variant='roomprofile' if room == 'kitchen' else 'roomtrim')
    args = (room, 'vulkan', 'roomhq', 6)
    base = dest / 'query-base.npy'
    trial = dest / 'query-capture.npy'
    baseline, _ = native(*args, **options, capture=base)
    row, _ = native(*args, **options, shared_query=True, batches=25, paired=True, capture=trial)
    a = np.array(row['reference_ms'][2:])
    b = np.array(row['batch_ms'][2:-1])
    row['ratio'] = float(np.median(b / a))
    row['errors'] = error(np.load(base), np.load(trial))
    row['baseline_hash'] = baseline['sha256']
    stats, _ = native(*args, **options, shared_query=True, stats=True)
    row['stats'] = stats['stats']
    print(room, np.median(a), np.median(b), row['ratio'], (b < a).sum(), row['errors'], flush=True)
    return row


if __name__ == '__main__':
    report = {room: measure(room) for room in ('kitchen', 'bathroom')}
    path = Path('docs/measurements/room-query.json')
    path.write_text(json.dumps(report, indent=2) + '\n', newline='\n')
    if any(r['sha256'] != r['baseline_hash'] for r in report.values()):
        raise SystemExit('HDR mismatch')
