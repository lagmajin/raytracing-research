"""Paired resident CPU comparison of BVH8 child ordering."""
import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

ROOT = Path('out/near_min')
BASE = ['--sah', '--avx2', '--compact8', '--reciprocal', '--cache-faces',
        '--sphere4', 'full', '3', '--workers', '1', '--camera-strata', '--resident', '3']
MODES = {'fixed': [], 'full': ['--near-first'], 'auto': ['--near-auto'], 'min': ['--near-min']}


def scenes():
    room = Path('scenes/cornell.rt').read_text()
    empty = '\n'.join(line for line in room.splitlines() if not line.startswith('sphere ')) + '\n'
    grid = empty + ''.join(f'sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n'
                           for i in range(30) for j in range(30))
    layers = empty + ''.join(f'sphere blue {(x-4)*.21:.6f} {.15+y*.21:.6f} {-.88+.16*z:.6f} .077\n'
                             for z in range(12) for x in range(9) for y in range(7))
    return {'grid': grid, 'layers': layers, 'room': room}


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, scene in scenes().items():
        path = ROOT / (name + '.rt')
        path.write_text(scene)
        for seed in range(401, 411):
            order = list(MODES)
            random.Random(seed).shuffle(order)
            reference = None
            for mode in order:
                image = ROOT / 'frame.pfm'
                subprocess.run(['build-x64/rt_render.exe', str(path), str(image), '4',
                                str(seed), '5', *BASE, *MODES[mode]], check=True,
                               stdout=subprocess.DEVNULL)
                pixels = read_pfm(image)
                if reference is None:
                    reference = pixels.copy()
                if not np.array_equal(reference, pixels):
                    raise AssertionError((name, seed, mode, float(np.max(np.abs(reference-pixels)))))
                meta = json.loads(Path(str(image) + '.json').read_text())
                rows.append(dict(scene=name, seed=seed, mode=mode,
                                 resident_ms=meta['resident_ms'], box_tests=meta['box_tests'],
                                 primitive_tests=meta['primitive_tests'], exact=True))
        (ROOT / 'results.json').write_text(json.dumps(rows, indent=2) + '\n')
        for mode in MODES:
            group = [r for r in rows if r['scene'] == name and r['mode'] == mode]
            times = [float(np.median(r['resident_ms'])) for r in group]
            print(name, mode, 'median/p95 ms', round(float(np.median(times)), 3),
                  round(float(np.percentile(times, 95)), 3), 'boxes/prims',
                  int(np.median([r['box_tests'] for r in group])),
                  int(np.median([r['primitive_tests'] for r in group])), flush=True)


if __name__ == '__main__':
    main()
