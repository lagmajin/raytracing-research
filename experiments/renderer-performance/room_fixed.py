"""Fixed projection, same primary samples. Never reuse lighting or final colors."""
import argparse
import json
from pathlib import Path

import numpy as np

from room_history import error
from room_shutter import native, dest


def measure(room, mask, bounce):
    kitchen = room == 'kitchen'
    variant = 'roomprofile' if kitchen else 'roomtrim'
    options = dict(ray_only=True, variant=variant)
    ref = dest / 'fixed-baseline.npy'
    trial = dest / 'fixed-trial.npy'
    args = (room, 'vulkan', 'roomhq')
    base, _ = native(*args, 1, **options, still=kitchen, panels=kitchen, openings=kitchen, capture=ref)
    options.update(still=True, panels=True, openings=True, fixed_primary=True, fixed_mask=mask, fixed_bounce=bounce)
    rows = {}
    for label, config in [('paired', dict(batches=23, paired=True)),
                          ('stream', dict(batches=100, stream=True)),
                          ('build', dict(stats=True))]:
        row, _ = native(*args, 6 if label == 'paired' else 1, **options, **config, capture=trial)
        row['errors'] = error(np.load(ref), np.load(trial))
        if row['sha256'] != base['sha256']:
            raise RuntimeError(f'{room} {label} mismatch {row["errors"]}')
        if label != 'build':
            times = np.array(row['batch_ms'][2:-1])
            row.update(median_ms=float(np.median(times)), mean_ms=float(times.mean()),
                       p95_ms=float(np.percentile(times, 95)), max_ms=float(times.max()),
                       within_5ms=int((times <= 5).sum()))
            if label == 'paired':
                reference = np.array(row['reference_ms'][2:])
                row.update(reference_median_ms=float(np.median(reference)),
                           ratio=float(np.median(times/reference)), wins=int((times < reference).sum()))
            print(room, label, row['median_ms'], row['p95_ms'], row.get('ratio'), flush=True)
        rows[label] = row
    return dict(reference=base, **rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mask', action='store_true', help='reuse active primary area samples')
    parser.add_argument('--bounce', action='store_true', help='include first bounce area samples')
    args = parser.parse_args()
    mask = args.mask
    path = Path('docs/measurements') / ('room-bounce.json' if args.bounce else 'room-mask.json' if mask else 'room-fixed.json')
    data = {}
    for scene in ('kitchen', 'bathroom'):
        data[scene] = measure(scene, mask, args.bounce)
        path.write_text(json.dumps(data, indent=2)+'\n', newline='\n')
