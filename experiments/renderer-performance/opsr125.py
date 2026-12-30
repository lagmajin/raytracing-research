"""Fixed attenuation ablation of OPSR equation 11, not a trained LUT."""
import argparse
import json
from pathlib import Path
import numpy as np
from mis_live130 import compile_one, session

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--api',choices=['both','dxr','vulkan'],default='both')
parser.add_argument('--extended-dxr',action='store_true',help='Run eight additional DXR seeds against a 64-walk reference')
args=parser.parse_args()
if args.extended_dxr:
    if args.api=='vulkan':
        parser.error('extended run requires DXR')
    args.api='dxr'
cases=[(307,32),(42,2),(113,2)]
if args.extended_dxr:
    cases=[(307,64)]+[(s,2) for s in (17,53,101,151,199,233,281,373)]
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.out.mkdir(exist_ok=False)
gammas=[None,0,32,16 if args.extended_dxr else 128]
for api in (['dxr','vulkan'] if args.api=='both' else [args.api]):
    results=[]
    files={}
    for seed,walks in cases:
        args.walks=walks
        args.area=walks*2
        args.seed=seed
        key=seed if api=='vulkan' else 0
        if key not in files:
            files[key]=[]
            for gamma in gammas:
                path=args.out/f'{api}-{key}-{gamma}.bin'
                flags=['-DRT_TRIANGLE_QUERY=1']
                if api=='vulkan':
                    flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
                if gamma is not None:
                    flags.append(f'-DRT_OPSR_256={gamma}')
                compile_one(api,path,flags)
                files[key].append(path)
        with session(api,args,files[key],f'{seed}') as frame:
            images=[frame(i,True).astype(float) for i in range(4)]
            if not all(np.isfinite(im).all() for im in images):
                raise ValueError('invalid image')
            assert np.array_equal(images[0],images[1])
            if walks>=32:
                ref=images[0]
            timings=[[] for _ in gammas]
            for b in range(4):
                for i in ([0,2,3] if b%2==0 else [3,2,0]):
                    frame(i)
                    timings[i].extend(frame(i) for _ in range(2 if walks>=32 else 12))
            for i in (0,2,3):
                diff=images[i]-ref
                def edge(im):
                    y=im.clip(0,1).mean(axis=2)
                    return np.sqrt(sum(np.mean(np.diff(y,axis=k)**2) for k in (0,1)))
                row=dict(edge_ratio=float(edge(images[i])/edge(images[0])),seed=seed,walks=walks,gamma=gammas[i],gpu_ms=float(np.median(timings[i])),
                         p95=float(np.percentile(timings[i],95)),mse=float(np.mean(diff*diff)),
                         mean_delta=float(diff.mean()),peak_error=float(abs(diff).max()),
                         changed=int(np.any(images[i]!=images[0],axis=2).sum()))
                print(api,row,flush=True)
                results.append(row)
            (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
            del images
