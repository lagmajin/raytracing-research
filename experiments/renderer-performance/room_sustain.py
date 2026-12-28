"""Report GPU time over the whole run and its tail, without clipping."""
import json
from pathlib import Path

import numpy as np

from room_shutter import native

folder = Path('docs/measurements')


def summary(values):
    t = np.asarray(values)
    assert np.isfinite(t).all() and (t > 0).all()
    return dict(frames=len(t), mean_ms=float(t.mean()), fps=float(1000 / t.mean()),
                median_ms=float(np.median(t)), p95_ms=float(np.percentile(t, 95)),
                max_ms=float(t.max()), within_5ms=int((t <= 5).sum()),
                excess_ms_per_frame=float(np.maximum(t - 5, 0).mean()))


def measure(room, api):
    if api == 'vulkan':
        expected = json.loads((folder / 'room-bounce.json').read_text())[room]['reference']['sha256']
        row, _ = native(room, api, 'roomhq', 1, ray_only=True, variant='roomprofile',
                        still=True, panels=True, openings=True, fixed_bounce=True,
                        batches=256, stream=True)
        # Final capture has a separate command range, keep it out of the stream.
        times = row['batch_ms'][:-1]
        assert len(times) == 255
    else:
        earlier = json.loads((folder / 'still-sustain.json').read_text())
        expected = next(r['sha256'] for r in earlier if r['room'] == room)
        row, _ = native(room, api, 'roomhq', 128, still=True)
        times = [x[0] for x in row['dxr_samples']]
        assert len(times) == 128
    if row['sha256'] != expected:
        raise RuntimeError(f'{room} {api} differs from the verified baseline')
    result = dict(room=room, api=api, sha256=expected, all_frames=summary(times),
                  first32=summary(times[:32]), after32=summary(times[32:]), ms=times)
    print(room, api, result['all_frames'], flush=True)
    return result


if __name__ == '__main__':
    order = [('kitchen','vulkan'), ('bathroom','dxr'), ('kitchen','dxr'), ('bathroom','vulkan')]
    results = []
    for pair in order + order[::-1]:
        results.append(measure(*pair))
        (folder / 'room-sustain.json').write_text(json.dumps(results, indent=2)+'\n', newline='\n')
