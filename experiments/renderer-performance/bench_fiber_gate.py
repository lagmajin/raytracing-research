"""Two concurrent local Vulkan WFL renderers. Report the gate wait separately."""
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from types import SimpleNamespace

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from render import command, read_pfm


def run(scene, out):
    out.mkdir(exist_ok=True,parents=True)
    reference=None
    rows=[]
    for batch,gate in enumerate((False,True,True,False)):
        a=SimpleNamespace(scene=scene,build=None,backend='vulkan',guides=None,spp=12,
                          seed=42,depth=4,gpu_memory='auto',scene_memory='auto',
                          fiber_shadow='auto',serialize_gpu=gate)
        tasks=[]
        start=time.perf_counter()
        try:
            for job in range(2):
                path=out/f'{batch}-{job}.pfm'
                cmd,env=command(a,path,True)
                env.update(RT_STUDIO_FRAMES='6',RT_STUDIO_TIMING='1')
                with path.with_suffix('.log').open('wb') as log:
                    tasks.append((subprocess.Popen(cmd,env=env,stdout=log,stderr=subprocess.STDOUT),path))
        finally:
            for proc,_ in tasks:
                proc.wait()
        elapsed=time.perf_counter()-start
        for proc,path in tasks:
            if proc.returncode:
                raise RuntimeError(path)
            log=path.with_suffix('.log').read_text(errors='replace')
            assert 'studio_sources=17 ' in log
            frames=list(map(float,re.search(r'studio_frames_ms=([0-9.,]+)',log)[1].split(',')))
            waits=list(map(float,re.findall(r'studio_slice_wait_ms=([0-9.eE+-]+)',log)))
            assert len(frames)==6 and bool(waits)==gate
            image=read_pfm(path)
            if reference is None:
                reference=image.copy()
            assert image.shape==(1080,1920,3) and np.isfinite(image).all()
            row=dict(batch=batch,gate=gate,group_seconds=elapsed,frames=frames,
                     median_ms=statistics.median(frames[1:]),wait_ms=sum(waits),
                     max_abs=float(np.max(np.abs(image-reference))))
            rows.append(row)
            print(row,flush=True)
        (out/'gate.json').write_text(json.dumps(rows,indent=2))


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]))
