"""Interleaved resident comparison of compact BVH8 SoA8 and AoSoA4x2."""
import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
from bench_near_min import BASE, scenes

ROOT = Path('out/tile_bvh')


def build_benchmark():
    rows = []
    for name in ('grid', 'layers', 'large'):
        path = ROOT / (name + '.rt')
        for trial in range(15):
            order = [0, 1]
            random.Random(trial).shuffle(order)
            for tile in order:
                image = ROOT / 'build.pfm'
                subprocess.run(['build-x64/rt_render.exe', str(path), str(image), '1', '501',
                                '2', *BASE[:-2], '--near-auto', *(['--tile-bvh4'] if tile else [])],
                               check=True, stdout=subprocess.DEVNULL)
                meta = json.loads(Path(str(image) + '.json').read_text())
                rows.append(dict(scene=name, trial=trial, tile=tile,
                                 build_ms=meta['custom_build_ms'], bytes=meta['bvh_active_bytes']))
    (ROOT / 'build-results.json').write_text(json.dumps(rows, indent=2) + '\n')
    for name in ('grid', 'layers', 'large'):
        print(name, 'build ms SoA/tile', [round(float(np.median(
            [r['build_ms'] for r in rows if r['scene'] == name and r['tile'] == m])), 3)
            for m in (0, 1)], flush=True)


def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    inputs = scenes()
    room = inputs['grid'].split('sphere ', 1)[0]
    inputs['large'] = room + ''.join(
        f'sphere blue {-0.94+x*.04:.6f} {.04+y*.08:.6f} {-0.94+z*.04:.6f} .019\n'
        for y in range(24) for z in range(48) for x in range(48))
    for name in ('many_lights', 'rough'):
        inputs[name] = Path('scenes', name + '.rt').read_text()
    rows = []
    for name, scene in inputs.items():
        path = ROOT / (name + '.rt')
        path.write_text(scene)
        for seed in range(501, 506):
            image = ROOT / 'frame.pfm'
            subprocess.run(['build-x64/rt_render.exe', str(path), str(image), '4', str(seed),
                            '5', *BASE[:-2], '--near-auto', '--resident-tile', '8'],
                           check=True, stdout=subprocess.DEVNULL)
            meta = json.loads(Path(str(image) + '.json').read_text())
            rows.append(dict(scene=name, seed=seed, timings=meta['resident_tile_ms'],
                             **{k: meta[k] for k in ('custom_build_ms', 'bvh_active_bytes',
                                                    'box_tests', 'primitive_tests')}))
        (ROOT / 'results.json').write_text(json.dumps(rows, indent=2) + '\n')
        group = [r for r in rows if r['scene'] == name]
        ms = [[t for row in group for m, t in row['timings'] if m == mode] for mode in (0, 1)]
        ratios = [np.median([t for m, t in row['timings'] if m == 0]) /
                  np.median([t for m, t in row['timings'] if m == 1]) for row in group]
        print(name, 'SoA/tile median,p95 ms',
              [(round(float(np.median(v)), 3), round(float(np.percentile(v, 95)), 3)) for v in ms],
              'paired speedup', round(float(np.median(ratios)), 4), flush=True)


if __name__ == '__main__':
    build_benchmark() if '--build' in sys.argv else main()
