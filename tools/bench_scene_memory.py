"""Compare native scene placement with identical Production shaders and sample counts."""
from pathlib import Path
from types import SimpleNamespace
import re
import subprocess
import sys
import time

import numpy as np
from render import ROOT, command, read_pfm


def compare(folder, scene, backend, mode):
    folder.mkdir(parents=True, exist_ok=False)
    studio = scene.with_suffix('.wfl').is_file()
    film = folder / 'latest.pfm'
    args = SimpleNamespace(scene=scene, backend=backend, build=None, spp=4, seed=42, depth=4, guides=None)
    schedule = ('original', mode, mode, 'original')
    if mode in ('lean','stream'):
        args.scene_memory = 'local' if backend=='dxr' else 'compact' if studio else 'wide'
        if backend=='vulkan':
            schedule += (mode,'original')
        elif studio:
            args.device_start='tail'
    for i, placement in enumerate(schedule):
        if mode in ('lean','stream'):
            args.preparation = placement
        else:
            args.scene_memory = placement
        cmd, env = command(args, film, studio)
        env['RT_STUDIO_TIMING'] = '1'
        if placement == 'host':
            cmd.remove('--local-scene')
        start = time.perf_counter()
        result = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True)
        wall = time.perf_counter() - start
        log = result.stdout + b'\n' + result.stderr
        (folder / f'{i}-{placement}.log').write_bytes(log)
        result.check_returncode()
        text = log.decode(errors='replace')
        ms = float(re.search(r'(?:gpu_dispatch_ms|workload_ms)=([\d.]+)', text)[1])
        usage = max(map(int, re.findall(r'studio_budget=\w+ local=(\d+)', text)))
        rgb = read_pfm(film)
        if not np.isfinite(rgb).all() or not np.any(rgb):
            raise ValueError('Invalid film')
        if i == 0:
            ref = rgb.copy()
        if ref.shape != rgb.shape:
            raise ValueError('Resolution mismatch')
        diff = rgb.astype(np.float64) - ref
        print(folder.name, placement, ms, round(wall,3), usage, np.max(abs(diff)),
              np.sqrt(np.mean(diff**2)), flush=True)


if __name__ == '__main__':
    root = Path(sys.argv[1])
    prep = sys.argv[2] if sys.argv[2] in ('lean','stream') else None
    for arg in sys.argv[3 if prep else 2:]:
        scene = Path(arg).resolve()
        studio = scene.with_suffix('.wfl').is_file()
        for api, mode in [('dxr','host' if studio else 'local'), ('vulkan','compact' if studio else 'wide')]:
            if prep=='stream' and api!='vulkan':
                continue
            compare(root / (scene.stem+'-'+api), scene, api, prep or mode)
