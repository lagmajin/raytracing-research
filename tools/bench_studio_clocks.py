"""Measure native timing markers against NVML graphics clock samples (single NVIDIA GPU)."""
import ctypes as c
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from render import ROOT, command, read_pfm


def run(scene, api, folder, repeats):
    lib = c.WinDLL('nvml.dll')
    dev = c.c_void_p()
    if lib.nvmlInit_v2() or lib.nvmlDeviceGetHandleByIndex_v2(0, c.byref(dev)):
        raise RuntimeError('NVML initialization')
    args = SimpleNamespace(scene=scene, backend=api, build=None, spp=4, seed=42, depth=4, guides=None)
    folder.mkdir(parents=True)
    for i in range(repeats):
        film = folder / f'{i}.pfm'
        late = i%4 in (1,2) if '--abba' in sys.argv else ('--late' in sys.argv or '--tail' in sys.argv)
        args.device_start = ('tail' if '--tail' in sys.argv else 'after-load') if late else 'early'
        cmd, env = command(args, film, scene.with_suffix('.wfl').exists())
        env['RT_STUDIO_TIMING'] = '1'
        if '--contiguous' in sys.argv:
            env['RT_CONTIGUOUS_AS'] = '1'
        if late and 'RT_LATE_DEVICE' not in env:
            raise ValueError('After-load requires DXR Studio')
        samples = []
        stamps = []
        start = time.perf_counter()
        with film.with_suffix('.out').open('wb') as out, film.with_suffix('.log').open('wb') as err:
            proc = subprocess.Popen(cmd, env=env, cwd=ROOT, stdout=out, stderr=subprocess.PIPE)
            def collect():
                for line in proc.stderr:
                    stamps.append((time.perf_counter()-start, line.decode(errors='replace').strip()))
                    err.write(line)
            thread = threading.Thread(target=collect)
            thread.start()
            while proc.poll() is None:
                clock = c.c_uint()
                if not lib.nvmlDeviceGetClockInfo(dev, 0, c.byref(clock)):
                    samples.append((time.perf_counter()-start, clock.value))
                time.sleep(.005)
            thread.join()
        wall = time.perf_counter()-start
        if proc.returncode:
            raise RuntimeError(stamps[-3:])
        data = film.with_suffix('.out').read_text(errors='replace')
        ms = float(re.search(('gpu_dispatch_ms' if api=='dxr' else 'workload_ms')+r'=([\d.]+)',data)[1])
        memory = max(int(s.split('local=')[1].split()[0]) for t,s in stamps if 'studio_budget=' in s)
        rgb = read_pfm(film)
        if not np.isfinite(rgb).all():
            raise ValueError(film)
        if not i:
            ref = rgb
        np.savetxt(film.with_suffix('.csv'),samples,delimiter=',')
        end = next(t for t,s in reversed(stamps) if 'studio_wait_ms=' in s)
        clocks = [v for t,v in samples if end-ms*.001 <= t <= end]
        print(i, args.device_start, round(wall,3),ms,memory,float(abs(rgb-ref).max()),clocks[::4],flush=True)
    lib.nvmlShutdown()


if __name__ == '__main__':
    run(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve(),int(sys.argv[4]))
