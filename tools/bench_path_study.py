"""Build and time opt-in local Wavefront experiments without replacing production shaders."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

import numpy as np

from render import ROOT, command, read_pfm


def compile_variants(coverage_only=False):
    jobs = []
    dx = ROOT/'build-hybrid-preview-dxr/pathtrace.dxil.wave'
    vk = ROOT/'build-hybrid-preview-vulkan/nri-shaders/nri_hybrid_direct_shadow.comp.spv.wave'
    for variant in ('study', 'delta', 'gi', 'combined', 'reservoir', 'hybrid', 'reuse', 'counts', 'reusecount', 'thin', 'thincount', 'tiles', 'residual', 'autogi', 'autogicount', 'segment', 'segmentcount', 'cost', 'costcount'):
        flags = []
        if variant.startswith(('segment','cost')):
            flags.append('-DWF_SEGMENT_COST=1')
            if variant.startswith('cost'):
                flags.append('-DWF_SUFFIX_COST=1')
            if variant.endswith('count'):
                flags.append('-DWF_REUSE_COUNTS=1')
        if variant in ('tiles','residual','autogi','autogicount'):
            flags.extend(['-DWF_TILE_GI=1','-DWF_SKIP_GI=1','-DWF_THIN_GI=1'])
            if variant != 'tiles':
                flags.append('-DWF_RESIDUAL_GI=1')
            if variant.startswith('autogi'):
                flags.append('-DWF_AUTO_GI=1')
                if coverage_only:
                    flags.append('-DWF_COVERAGE_ONLY=1')
            if variant.endswith('count'):
                flags.append('-DWF_REUSE_COUNTS=1')
        if variant in ('delta', 'combined', 'hybrid'):
            flags.append('-DWF_DELTA_PATH=1')
        if variant in ('gi', 'combined'):
            flags.append('-DWF_SPATIAL_GI=1')
        if variant in ('thin','thincount'):
            flags.append('-DWF_THIN_GI=1')
        if variant in ('reuse','reusecount','thin','thincount'):
            flags.append('-DWF_SKIP_GI=1')
        if variant in ('counts','reusecount','thincount'):
            flags.append('-DWF_REUSE_COUNTS=1')
        if variant in ('reservoir','hybrid'):
            flags.append('-DWF_PATH_RESERVOIR=1')
        jobs.append(['glslangValidator', '-V', '--target-env', 'vulkan1.2', '-S', 'comp',
                     '-DRT_PATH_WAVE=1', *flags, 'shaders/nri_hybrid_direct_shadow.comp',
                     '-o', f'{vk}.{variant}'])
        for name in ('', '.checker'):
            for phase in range(3):
                jobs.append(['dxc', '-T', 'cs_6_5', '-E', 'main', '-O3', '-DRT_PATH_WAVE=1',
                             '-DRT_NO_STATS=1', *flags, *(['-DRT_CHECKER=1'] if name else []),
                             f'-DWF_PHASE={phase}', '-Fo', f'{dx}.{variant}{name}.{phase}',
                             'shaders/pathtrace.hlsl'])
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda cmd: subprocess.run(cmd, cwd=ROOT, check=True), jobs))


def run(api, scene, mode, spp, folder, index, retire, resident):
    studio = scene.with_suffix('.wfl').exists()
    film = folder/f'{api}-{scene.stem}-{mode}-{spp}-{index}.pfm'
    opts = SimpleNamespace(backend=api, build=None, scene=scene, guides=None, spp=spp, depth=4, seed=42)
    cmd, env = command(opts, film, studio, inline=True)
    if not studio:
        cmd.append('--path-adaptive' if retire else '--path-wave')
    for key in ('RT_STUDIO_NTC','RT_STUDIO_GLASS','RT_STUDIO_INDIRECT','RT_STUDIO_LUT'):
        env.pop(key, None)
    env['RT_PATH_STUDY'] = mode
    log = film.with_suffix('.log')
    commands = None
    if resident:
        if not studio:
            raise ValueError('Resident study requires a Studio scene with .wfl')
        cmd.append('--studio-service')
        commands = 'trace 0 0 0\n'*9+'view 0 0 0\nquit\n'
    with log.open('w') as f:
        subprocess.run(cmd, cwd=ROOT, env=env, check=True, stdout=f, stderr=subprocess.STDOUT,
                       text=True, input=commands)
    key = 'gpu_dispatch_ms' if api=='dxr' else 'workload_ms'
    if resident:
        frames = re.findall(r'view_done gpu_ms=([0-9.eE+-]+)', log.read_text())
        assert len(frames)==10
        t = float(np.median(list(map(float, frames[2:9]))))
    else:
        t = float(re.search(key+r'=([0-9.eE+-]+)', log.read_text()).group(1))
    rgb = read_pfm(film)
    assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all()
    return t, rgb


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--retire', action='store_true', help='resample completed indirect paths in adaptive mode')
    p.add_argument('--build-only', action='store_true')
    p.add_argument('--coverage-only', action='store_true', help='Build autogi without the contrast test')
    p.add_argument('--resident', action='store_true', help='Studio only, median of seven trace-only GPU frames')
    p.add_argument('--build', action='store_true')
    p.add_argument('--out', type=Path, default=ROOT/'out/path-study')
    p.add_argument('--scenes', type=Path, nargs='+', default=[ROOT/'out/interiors/kitchen/kitchen.rt',
                                                           ROOT/'out/interiors/studio/normal.rt'])
    p.add_argument('--apis', nargs='+', default=['dxr','vulkan'])
    p.add_argument('--rounds', type=int, default=2)
    args = p.parse_args()
    if args.build or args.build_only:
        compile_variants(args.coverage_only)
    if args.build_only:
        raise SystemExit(0)
    if args.rounds<1:
        p.error('At least one round required')
    folder = args.out.resolve()
    if args.resident:
        folder = folder/'resident'
    if args.retire:
        folder = folder/'retire'
    folder.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes:
        for api in args.apis:
            modes = ['base','split','reservoir','hybrid'] if args.retire else ['base','split','gi','both']
            _, ref = run(api, scene.resolve(), 'base', 32, folder, 0, args.retire, False)
            times = {k:[] for k in modes}
            for i in range(args.rounds):
                for mode in modes[::1 if i%2==0 else -1]:
                    t, rgb = run(api, scene.resolve(), mode, 4, folder, i, args.retire, args.resident)
                    if i==0 and mode=='base':
                        base = rgb
                    times[mode].append(t)
                    print(scene.stem, api, i, mode, t, 'RMSE', np.mean((rgb-ref)**2)**.5,
                          'changed', np.count_nonzero(np.any(rgb!=base,axis=2)),
                          'peak', np.max(np.abs(rgb-base)), flush=True)
            print(scene.stem, api, {k:float(np.median(v)) for k,v in times.items()}, flush=True)
