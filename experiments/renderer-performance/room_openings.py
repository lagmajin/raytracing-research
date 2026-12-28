"""Resident trials with a common reference. Run from the repository root."""
import json
from pathlib import Path
import numpy as np
from room_shutter import native, dest
from room_history import error


def measure(room):
    rows = []
    # Different light metadata for the two candidates. Pair each with a
    # shader that ignores the packed lanes, never with the other candidate.
    variant = 'roomprofile' if room == 'kitchen' else 'roomtrim'
    base = dest / 'opening-reference.npy'
    trial = dest / 'opening-test.npy'
    native(room, 'vulkan', 'roomhq', 6, ray_only=True, variant=variant, capture=base)
    for opening in (False, True, True, False):
        row, _ = native(room, 'vulkan', 'roomhq', 6, ray_only=True, variant=variant,
                        still=True, panels=True, openings=opening, batches=21, paired=True, capture=trial)
        ref = np.array(row['reference_ms'][2:])
        test = np.array(row['batch_ms'][2:-1])
        row.update(opening=opening, ratio=float(np.median(test/ref)), wins=int((test < ref).sum()),
                   gpu_ms=float(np.median(test)), errors=error(np.load(base), np.load(trial)))
        print(room, opening, row['panels'], row['gpu_ms'], row['ratio'], row['wins'], row['errors'], flush=True)
        rows.append(row)
    stats, _ = native(room, 'vulkan', 'roomhq', 2, ray_only=True, variant=variant,
                      still=True, panels=True, openings=True, stats=True)
    return dict(rows=rows, stats=stats['stats'])


if __name__ == '__main__':
    results = {}
    for scene in ('kitchen', 'bathroom'):
        results[scene] = measure(scene)
        Path('docs/measurements/room-openings.json').write_text(json.dumps(results, indent=2)+'\n', newline='\n')
        if any(r['errors']['max_abs'] for r in results[scene]['rows']):
            raise SystemExit('HDR mismatch')
