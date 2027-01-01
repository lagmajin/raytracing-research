"""Measure resident Studio shadow variants. Counter draws are separate from beauty."""
import argparse
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'apps/ray_studio'))
from resident import Resident


def measure(scene, output, api, variant, stages=False, split_material=False, daylight_pso=False):
    counters = variant.endswith('-counts')
    mode = variant.removesuffix('-counts')
    opts = dict(backend=api, depth=5, visibility='' if mode == 'base' else mode,
                visibility_counts=counters, stage_timing=stages, split_material=split_material, daylight_pso=daylight_pso)
    renderer = Resident()
    try:
        renderer.begin(scene.resolve(), opts, (api, variant), 16)
        times = []
        for index in range(1 if counters else 3):
            rgb = renderer.draw([0]*5, 32, lambda *_: None)
            if not np.isfinite(rgb).all():
                raise ValueError('nonfinite film')
            if counters:
                totals = rgb.sum((0, 1), dtype=np.float64)
                if np.any(rgb < 0) or np.any(rgb != np.floor(rgb)) or totals[0] <= 0:
                    raise ValueError('expected a counter film')
                print(api, mode, 'requested, exact, stochastic', *totals.astype(np.int64), flush=True)
                return
            times.append(renderer.gpu_ms)
            if stages:
                stages_ms = np.asarray(renderer.stage_ms)
                if stages_ms.shape != (32,3) or not np.isfinite(stages_ms).all():
                    raise ValueError(f'incomplete GPU timestamps: {stages_ms.shape}')
                print(api, mode, 'intersection material shadow (ms)', *stages_ms.sum(axis=0), flush=True)
            if renderer.shadow_steps:
                print(api, mode, '75% skip batches', sum(v for v,_ in renderer.shadow_steps),
                      '/',len(renderer.shadow_steps), flush=True)
            if index == 0:
                with (output / (api+mode+'.pfm')).open('wb') as stream:
                    stream.write(f'PF\n{rgb.shape[1]} {rgb.shape[0]}\n-1.0\n'.encode())
                    rgb[::-1].astype('<f4').tofile(stream)
        print(api, mode, 'ms', *times, 'median', np.median(times), flush=True)
    finally:
        renderer.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stages', action='store_true', help='Instrumented run, use separate output from beauty timings')
    parser.add_argument('scene', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('api', choices=['dxr', 'vulkan'])
    parser.add_argument('variants', nargs='+', choices=['base','distance','correct','both',
                                                        'distance-counts','correct-counts','both-counts',
                                                        'early','neeat','combined','early-counts','neeat-counts','combined-counts',
                                                        'tile','occlusion','auto','all','tile-counts','occlusion-counts','auto-counts','all-counts'])
    parser.add_argument('--split-material', action='store_true', help='Use the dedicated surface and delta/emitter pipelines')
    parser.add_argument('--daylight-pso', action='store_true', help='Specialize Vulkan light selection for supported daylight records')
    args = parser.parse_args()
    args.output.mkdir(exist_ok=True, parents=True)
    for variant in args.variants:
        measure(args.scene, args.output, args.api, variant, args.stages, args.split_material, args.daylight_pso)
