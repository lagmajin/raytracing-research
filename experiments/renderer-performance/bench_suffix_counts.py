"""First-update path counts and independent beauty capture for the Studio suffix study."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from render import command, read_pfm

scene, directory, api=sys.argv[1:]
root=Path(directory)
root.mkdir(parents=True,exist_ok=True)
for counts in (False,True):
    for mode in ('auto','diffuse-rr'):
        prefix=root/(api+'-'+mode+('-counts' if counts else '-first'))
        film=prefix.with_suffix('.pfm')
        options=SimpleNamespace(scene=Path(scene).resolve(strict=True),build=None,backend=api,
            guides=None,spp=12,seed=42,depth=4,gpu_memory='auto',scene_memory='auto',
            fiber_blas=os.environ['BENCH_LAYOUT_'+api.upper()],
            fiber_plan=os.getenv('BENCH_PLAN_'+api.upper()),fiber_shadow=mode)
        cmd,env=command(options,film,True)
        for key in ('RT_STUDIO_FRAMES','RT_STUDIO_RAYS','RT_STUDIO_TIMING'):
            env.pop(key,None)
        if counts:
            # Counter output and the indirect postfilter share one history plane.
            env.pop('RT_STUDIO_INDIRECT',None)
            env.update(RT_STUDIO_RAYS='1',RT_STUDIO_FOCUS='1',RT_STUDIO_TIMING='1')
        else:env.update(RT_STUDIO_FRAMES='1',RT_STUDIO_TIMING='1')
        with prefix.with_suffix('.log').open('w') as log:
            subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        assert 'studio_sources=17 ' in prefix.with_suffix('.log').read_text(errors='replace')
        if counts:
            image=read_pfm(film)
            assert np.isfinite(image).all() and (image>=0).all() and (image==np.floor(image)).all()
            rays=dict(zip(('camera','indirect','shadow'),map(int,image.sum(axis=(0,1),dtype=np.float64))))
            # DXR's stable shadow kernel bypasses wfCountRay. Zero would be misleading.
            if api=='dxr':rays['shadow']=None
            assert rays['camera']>0 and rays['indirect']>0
            print(api,mode,rays,flush=True)
            prefix.with_suffix('.json').write_text(json.dumps(rays))
