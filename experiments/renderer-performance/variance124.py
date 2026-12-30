"""Kitchen #124 global variance pilot. No per-pixel BPT tables."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from mis_live130 import compile_one, session, measure

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
args=parser.parse_args()
args.out.mkdir(exist_ok=False)
args.room=Path('out/interiors/kitchen')
args.triangles=True
for api in ('dxr','vulkan'):
    start=time.perf_counter()
    results={}
    for seed in (307,19,71,42,113,151):
        args.seed=seed
        args.walks=32 if seed==307 else 2
        args.area=2*args.walks
        if api=='vulkan' or seed==307:
            files=[]
            for factor in (0,1,2,4):
                flags=['-DRT_TRIANGLE_QUERY=1']
                if api=='vulkan':
                    flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
                if factor:
                    flags.extend(['-DRT_MIS_BALANCE_256=256',f'-DRT_NEE_FACTOR={factor}'])
                path=args.out/f'{api}-{factor}.bin'
                compile_one(api,path,flags)
                files.append(path)
        with session(api,args,files,str(seed)) as frame:
            if seed==307:
                ref=frame(0,True).astype(float)
                assert np.isfinite(ref).all()
                continue
            images=[frame(i,True).copy() for i in range(4)]
            assert all(np.isfinite(x).all() for x in images)
            if seed==19:
                pilot=images
                continue
            if seed==71:
                variance=[float(np.mean((a.astype(float)-b)**2)/2) for a,b in zip(images,pilot)]
                results.update(variance=variance,chosen=[1,2,4][np.argmin(variance[1:])],setup_s=time.perf_counter()-start)
                del pilot
            else:
                times=measure(frame,[0,1,2,3],6,8)
                rows=[]
                for i,image in enumerate(images):
                    e=image-ref
                    rows.append([float(np.mean(e*e)),float(e.mean()),float(abs(e).max()),*np.percentile(times[i],[50,95,99]).tolist()])
                results[seed]=rows
            print(api,seed,results.get(seed,results.get('variance')),flush=True)
            (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
