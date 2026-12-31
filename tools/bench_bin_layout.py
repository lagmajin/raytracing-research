"""Paired 4 spp Wavefront material and geometry comparisons. Use a fresh output directory."""
import re, subprocess, sys
from types import SimpleNamespace
from pathlib import Path
import numpy as np
from render import ROOT, command, read_pfm


def measure(folder, scene, api, passes, modes=('base', 'hot', 'vector', 'geometry')):
    studio = scene.with_suffix('.wfl').exists()
    args = SimpleNamespace(scene=scene, backend=api, build=None, spp=4, seed=42, depth=4, guides=None)
    for run in range(passes):
        for mode in modes[::1 if run % 2 == 0 else -1]:
            film = folder / f'{scene.stem}-{api}-{mode}-{run}.pfm'
            args.profile = 'custom' if mode in ('hot', 'vector') else 'production'
            args.route = mode + '-bin' if args.profile == 'custom' else 'base'
            cmd, env = command(args, film, studio)
            env['RT_STUDIO_TIMING'] = '1'
            if mode in ('hot', 'vector'):
                assert env['RT_BIN_LAYOUT'] == mode
            elif mode == 'geometry':
                if api == 'vulkan':
                    env['RT_IDENTITY_INDEX'] = '1'
                elif studio:
                    env['RT_NONINDEXED'] = '1'
                else:
                    cmd.append('--index-vertices')
            log = film.with_suffix('.log')
            result = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True)
            log.write_bytes(result.stdout + b'\n' + result.stderr)
            result.check_returncode()
            data = log.read_text(errors='replace')
            metric = 'gpu_dispatch_ms' if api == 'dxr' else 'workload_ms'
            ms = float(re.search(metric + r'=([0-9.eE+-]+)', data)[1])
            memory = max(map(int, re.findall(r'studio_budget=\w+ local=(\d+)', data)), default=None)
            rgb = read_pfm(film)
            if not np.isfinite(rgb).all():
                raise ValueError(film)
            if run == 0 and mode == 'base':
                ref = rgb
            diff = rgb.astype(np.float64) - ref
            print(film.stem, rgb.shape, ms, memory, np.max(abs(diff)), np.sqrt(np.mean(diff**2)), flush=True)


if __name__ == '__main__':
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    for name in sys.argv[2:]:
        for api in ('dxr', 'vulkan'):
            measure(folder, Path(name).resolve(), api, 2)
