"""#120 Fixed and shifted focus budgets. Reference files from variance124.py."""
import argparse
import json
from pathlib import Path
import numpy as np
from mis_live130 import compile_one, session, measure, read_pfm

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--reference',type=Path,default=Path('out/variance124'))
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.out.mkdir(exist_ok=False)
y,x=np.ogrid[:1080,:1920]
for api in ('vulkan','dxr'):
    ref=read_pfm(args.reference/f'{api}-307.pfm').astype(float)
    results=[]
    for seed in (42,113):
        args.seed=seed
        if seed==42 or api=='vulkan':
            files=[]
            for focus in (0,50,30,70):
                flags=['-DRT_TRIANGLE_QUERY=1']
                if api=='vulkan':
                    flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
                if focus:
                    flags.append(f'-DRT_FOCUS120={focus}')
                path=args.out/f'{api}-{focus}.bin'
                compile_one(api,path,flags)
                files.append(path)
        with session(api,args,files,str(seed)) as frame:
            images=[frame(i,True).copy() for i in range(4)]
            times=measure(frame,[0,1,2,3],8,8)
            for i,focus in enumerate((0,50,30,70)):
                mask=((x+.5)/1920-(focus or 50)/100)**2+((y+.5)/1080-.5)**2<.08999
                e=(images[i]-ref)**2
                assert np.isfinite(e).all()
                row=dict(seed=seed,focus=focus,gpu_ms=np.percentile(times[i],[50,95]).tolist(),
                         mse=e.mean(),outer=e[~mask].mean(),center=e[mask].mean(),
                         center_max_delta=float(abs(images[i][mask]-images[0][mask]).max()))
                print(api,row,flush=True)
                results.append(row)
        (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
