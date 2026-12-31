"""Calibrate exact offline GPU preparation independently from transport studies."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
from types import SimpleNamespace

import numpy as np
from render import ROOT, command, read_pfm
from studio_profiles import history_file


def measure(a):
    studio = a.scene.with_suffix('.wfl').is_file()
    key = history_file(a)
    if not key:
        raise ValueError('No stable history key for this device or input')
    modes = ['original', 'local'] if a.backend == 'dxr' else ['original', 'wide', 'compact']
    if getattr(a,'gpu_allocations',False):
        modes=['original','gpu-local','gpu-pool','gpu-pack','gpu-release','gpu-all','gpu-lean']
        if a.backend=='vulkan' and not studio:
            modes+=['gpu-hot','gpu-ray-hot']
    if getattr(a,'host_packed',False):
        if a.backend!='vulkan' or studio:
            raise ValueError('Host-packed requires a standard Vulkan scene')
        modes = ['original','host-packed']
    rows = {m: [] for m in modes}
    with tempfile.TemporaryDirectory() as tmp:
        film = Path(tmp)/'latest.pfm'
        for i in range(a.rounds):
            for m in modes[::1 if i%2 == 0 else -1]:
                opts = SimpleNamespace(**vars(a), profile='production', guides=None, build=None,
                                       scene_memory=m, preparation='original' if m=='original' else 'lean',
                                       device_start='tail' if m=='local' else 'early')
                if m.startswith('gpu-'):
                    opts.gpu_memory=m[4:]
                    opts.scene_memory=opts.preparation='original'
                    opts.device_start='early'
                cmd, env = command(opts, film, studio)
                env['RT_STUDIO_TIMING'] = '1'
                film.unlink(missing_ok=True)
                start = time.perf_counter()
                result = subprocess.run(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                wall = time.perf_counter()-start
                log = (result.stdout+b'\n'+result.stderr).decode(errors='replace')
                if result.returncode:
                    raise RuntimeError(log[-1200:])
                marker = 'gpu_dispatch_ms' if a.backend == 'dxr' else 'workload_ms'
                match = re.search(marker+r'=([0-9.eE+-]+)',log)
                usage = re.findall(r'studio_budget=\w+ local=(\d+)',log)
                if not match or not usage:
                    raise RuntimeError('GPU timing or memory counters unavailable')
                ms = float(match[1])
                local = max(map(int,usage))
                rgb = read_pfm(film)
                if not np.isfinite(rgb).all() or not np.any(rgb) or not 0 < ms < float('inf') or local <= 0:
                    raise ValueError('Invalid measurement')
                if not i and m=='original':
                    ref = rgb.copy()
                if ref.shape != rgb.shape:
                    raise ValueError('Resolution mismatch')
                diff = rgb.astype(np.float64)-ref
                row = dict(ms=ms, wall=wall, local=local, peak=float(abs(diff).max()),
                           rmse=float(np.sqrt(np.mean(diff**2))))
                rows[m].append(row)
                print(a.scene.stem,a.backend,m,row,flush=True)
    if key != history_file(a):
        raise RuntimeError('Inputs changed during measurement')
    return key, rows


def choose(rows, memory_ratio=1.3):
    """Every matched pair must pay for any additional local memory."""
    base = rows['original']
    if len(base) < 2 or any(r['peak'] != 0 for r in base):
        return 'original'
    eligible = {}
    for mode, trials in rows.items():
        if mode == 'original' or len(trials) != len(base):
            continue
        costs = []
        for r, b in zip(trials, base):
            ratio = r['local']/b['local']
            cost = r['wall']/b['wall'] * max(1, ratio)
            if (r['peak'] != 0 or ratio > memory_ratio or cost >= .98
                    or r['ms'] > b['ms'] * 1.02):
                break
            costs.append(cost)
        else:
            eligible[mode] = max(costs)
    return min(eligible, key=eligible.get, default='original')


def save(key, rows, memory_ratio, rejected=None):
    path = key.with_suffix('.prep.json')
    selected = choose(rows, memory_ratio)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w') as stream:
        json.dump(dict(version=1, key=path.name, selected=selected, rows=rows,
                       memory_ratio=memory_ratio, rejected=rejected), stream, indent=2, allow_nan=False)
    Path(stream.name).replace(path)
    print('selected', selected, path.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('--backend', choices=('dxr','vulkan'), required=True)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument('--gpu-allocations', action='store_true', help='Compare scene allocation and BLAS memory modes')
    modes.add_argument('--host-packed', action='store_true', help='Compare standard Vulkan against packed host buffers only')
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--spp', type=int, default=4)
    parser.add_argument('--depth', type=int, default=4)
    parser.add_argument('--seed', type=int, default=42)
    parser.add_argument('--memory-ratio', type=float, default=1.3)
    a = parser.parse_args()
    a.scene = a.scene.resolve(strict=True)
    if (a.scene.suffix.lower() != '.rt' or a.rounds < 2 or not 1 <= a.spp <= 64
            or not 1 <= a.depth <= 16 or not 0 < a.memory_ratio < float('inf')):
        parser.error('Use .rt, >=2 rounds, 1..64 spp, depth 1..16 and a positive finite memory ratio')
    ratio = vars(a).pop('memory_ratio')
    key, rows = measure(a)
    rejected = None
    if (a.backend=='vulkan' and not a.host_packed and not a.gpu_allocations and not a.scene.with_suffix('.wfl').exists()
            and choose(rows, ratio)=='original'):
        print('No local layout qualified. Checking packed host buffers against a fresh control.')
        a.host_packed = True
        retry_key, retry = measure(a)
        if key != retry_key:
            raise RuntimeError('Inputs changed between placement trials')
        rejected, rows = rows, retry
    save(key, rows, ratio, rejected)
