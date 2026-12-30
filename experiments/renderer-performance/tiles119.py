"""Train a Kitchen 8x4 guide on independent seeds, then freeze it for evaluation."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from mis_live130 import compile_one, session, measure, read_pfm
from moving_policy130 import display

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--reference',type=Path,default=Path('out/variance124'))
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.out.mkdir(exist_ok=False)
for api in ('dxr','vulkan'):
    start=time.perf_counter()
    ref=read_pfm(args.reference/f'{api}-307.pfm')
    results={}
    mask=None
    for seed in (37,101,139,229,317):
        args.seed=seed
        if seed in (37,139) or api=='vulkan':
            files=[]
            opts=[[],['-DRT_GUIDE119=1']]
            if mask is not None:
                opts.append(opts[1]+[f'-DRT_GUIDE_MASK={mask}u'])
            for i,extra in enumerate(opts):
                flags=['-DRT_TRIANGLE_QUERY=1']
                if api=='vulkan':
                    flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
                path=args.out/f'{api}-{seed}-{i}.bin'
                compile_one(api,path,flags+extra)
                files.append(path)
        with session(api,args,files,str(seed)) as frame:
            images=[frame(i,True) for i in range(len(files))]
            if seed==37:
                pilot=images
                continue
            if seed==101:
                var=[np.minimum((a-b)**2,64.).reshape(4,270,8,240,3).mean(axis=(1,3,4)) for a,b in zip(images,pilot)]
                mask=sum(1<<i for i,v in enumerate((var[1]<.98*var[0]).flat) if v)
                results.update(mask=mask,pilot_s=time.perf_counter()-start)
                print(api,results,flush=True)
                continue
            for i in range(3):
                for _ in range(4):
                    frame(i)
            times=measure(frame,[0,1,2],8,10)
            rows=[]
            for i,im in enumerate(images):
                err=im-ref
                rows.append([np.mean(err**2),np.mean(err),abs(err).max(),*np.percentile(times[i],[50,95,99])])
                if seed==139:
                    display(im,args.out/f'{api}-{i}.png')
            results[seed]=rows
            print(api,seed,rows,flush=True)
            (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
