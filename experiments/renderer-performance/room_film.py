"""Compare shifted sensor rays to a full retrace at the same film offset."""
import json
from pathlib import Path
import numpy as np

from room_shutter import native, dest
from room_history import error


def measure(room, step):
    args = (room, 'vulkan', 'roomhq', 6)
    params = dict(ray_only=True, variant='roomprofile', still=True,
                  panels=True, openings=True, film_step=step)
    reference = dest / 'film-reference.npy'
    candidate = dest / 'film-candidate.npy'
    full, _ = native(*args, **params, capture=reference)
    row, _ = native(*args, **params, fixed_primary=True, paired=True,
                    batches=17, capture=candidate)
    a = np.array(row['reference_ms'][2:])
    b = np.array(row['batch_ms'][2:-1])
    row.update(step=step, baseline_hash=full['sha256'],
               errors=error(np.load(reference), np.load(candidate)),
               reference_median=float(np.median(a)), median=float(np.median(b)),
               ratio=float(np.median(b/a)), wins=int((b<a).sum()))
    print(room, step, row['reference_median'], row['median'], row['ratio'], row['errors'], flush=True)
    if row['sha256'] != full['sha256']:
        raise RuntimeError('shifted HDR mismatch')
    return row


if __name__ == '__main__':
    rows = []
    for step in [(16, -8), (-3.5, 1.25), (4096, 0)]:
        for room in ('kitchen', 'bathroom'):
            rows.append(measure(room, step))
            Path('docs/measurements/room-film.json').write_text(json.dumps(rows, indent=2)+'\n', newline='\n')
