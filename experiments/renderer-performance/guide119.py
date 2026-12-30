"""Kitchen directional mixture pilot. 0 cosine, 1 -Z, 2 +Y, 3 +Z."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from mis_live130 import compile_one, session, measure

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--robust',action='store_true')
args=parser.parse_args()
args.out.mkdir(exist_ok=False)
args.room=Path('out/interiors/kitchen')
args.triangles=True
for api in ('dxr','vulkan'):
    start=time.perf_counter()
    results={}
    for seed in ((307,23,89,61,127,197) if args.robust else (307,19,71,42,113,151)):
        args.seed=seed
        args.walks=32 if seed==307 else 2
        args.area=2*args.walks
        if api=='vulkan' or seed==307:
            files=[]
            for factor in (0,1,2,3):
                flags=['-DRT_TRIANGLE_QUERY=1']
                if api=='vulkan':
                    flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
                if factor:
                    flags.append(f'-DRT_GUIDE119={factor}')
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
            if seed in (19,23):
                pilot=images
                continue
            if seed in (71,89):
                variance=[float(np.mean((a.astype(float)-b)**2)/2) for a,b in zip(images,pilot)]
                # Robust pilot uses a bounded display proxy only for selection.
                score=variance
                if args.robust:
                    score=[float(np.mean((a/(1+abs(a))-b/(1+abs(b)))**2)/2) for a,b in zip(images,pilot)]
                results.update(variance=variance,score=score,chosen=int(np.argmin(score)),setup_s=time.perf_counter()-start)
                del pilot
            else:
                for slot in range(4):
                    for _ in range(4):
                        frame(slot)
                times=measure(frame,[0,1,2,3],8,10)
                rows=[]
                for i,image in enumerate(images):
                    e=image-ref
                    rows.append([float(np.mean(e*e)),float(e.mean()),float(abs(e).max()),*np.percentile(times[i],[50,95,99]).tolist()])
                results[seed]=rows
            print(api,seed,results.get(seed,results.get('variance')),flush=True)
            (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
