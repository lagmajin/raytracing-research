"""Full HD single-frame comparison. Fresh renderer per seed, resident timing."""
import argparse
import json
import time
from pathlib import Path
import numpy as np
from mis_live130 import compile_one, session, measure, read_pfm
from moving_policy130 import display

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--reference',type=Path,default=Path('out/variance124'))
modes=parser.add_mutually_exclusive_group()
parser.add_argument('--repeat99',action='store_true')
modes.add_argument('--shader99',action='store_true')
modes.add_argument('--filter',action='store_true')
parser.add_argument('--visibility',type=Path)
modes.add_argument('--rosen',action='store_true')
modes.add_argument('--rosen-check',action='store_true')
modes.add_argument('--mars',action='store_true')
modes.add_argument('--pilot',action='store_true')
modes.add_argument('--gradient',action='store_true')
parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
args=parser.parse_args()
if args.repeat99 and not args.shader99:
    parser.error('--repeat99 requires --shader99')
if args.visibility and (args.shader99 or args.mars or args.filter or args.pilot or args.gradient):
    parser.error('--visibility requires the Rosenblatt sweep')
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.out.mkdir(exist_ok=False)
for api in (['dxr','vulkan'] if args.api=='both' else [args.api]):
    ref=read_pfm(args.reference/f'{api}-307.pfm')
    results={}
    if args.pilot:
        start=time.perf_counter()
        pilot=read_pfm(args.reference/f'{api}-19.pfm') @ np.array([.2126,.7152,.0722])
        delta=abs(np.diff(pilot,axis=1,append=pilot[:,-1:]))
        risk=np.pad(delta,((0,8),(0,0))).reshape(17,64,30,64).max(axis=(1,3))
        def mask(q):
            safe=risk<np.quantile(risk,q)
            rows=safe.astype(np.int64) @ (1 << np.arange(30))
            return '-DRT_RR_ROWS='+','.join(f'{v}u' for v in rows)
        masks=[mask(.25),mask(.5)]
        print(api,'mask_ms',1000*(time.perf_counter()-start),flush=True)
    seeds=(19,71,42,113,151) if args.mars else (42,113,151)
    for seed in ((233,349,457) if args.rosen_check or args.repeat99 else seeds):
        args.seed=seed
        files=[]
        variants=[[],['-DRT_ISRR=2'],['-DRT_ISRR=2','-DRT_PAIR_SEED'],['-DRT_ISRR=3','-DRT_PAIR_SEED']]
        if args.pilot:
            variants=[[],['-DRT_ISRR=2']]+[['-DRT_ISRR=2',m] for m in masks]
        if args.mars:
            variants=[[]]+[['-DRT_MIS_BALANCE_256=256',f'-DRT_MARS109={n}'] for n in (1,2,4)]
        if args.rosen or args.rosen_check or args.visibility:
            base=['-DRT_MIS_BALANCE_256=256','-DRT_MARS109='+('2' if api=='dxr' else '4')]
            variants=[base]+[base+[f'-DRT_ROSEN106={n}'] for n in (1,2,3)]
        if args.visibility:
            table=np.loadtxt(args.visibility,dtype=np.uint32)
            if table.shape!=(16,6):
                raise ValueError('expected 16 Kitchen pilot cells')
            vis='-DRT_VIS106='+','.join(f'{v}u' for v in table[:,0])
            conditional=base+['-DRT_ROSEN106=2']
            variants=[base,conditional,conditional+[vis],conditional+[vis,'-DRT_VIS_ONLY106']]
        if args.shader99:
            base=['-DRT_MIS_BALANCE_256=256','-DRT_MARS109='+('2' if api=='dxr' else '4')]
            from mars109 import kitchen_flags
            lean,fast=kitchen_flags(api)[:1],kitchen_flags(api)[1:]
            variants=[base,base+fast,base+lean,base+fast+lean]
        if args.gradient:
            paired=['-DRT_ISRR=2','-DRT_PAIR_SEED']
            variants=[[],paired,paired+['-DRT_RR_GRADIENT=5'],paired+['-DRT_RR_GRADIENT=25']]
        if args.filter:
            variants=[[],['-DRT_VGF=1'],['-DRT_VGF=2'],['-DRT_VGF=3']]
        for i,extra in enumerate(variants):
            flags=['-DRT_TRIANGLE_QUERY=1',f'-DRT_TICKET119={seed}']+extra
            if api=='vulkan':
                flags.extend([f'-DRT_AREA_TEST_SEED={seed}',f'-DRT_WALK_TEST_SEED={seed}'])
            path=args.out/f'{api}-{i}.bin'
            compile_one(api,path,flags)
            files.append(path)
        with session(api,args,files,str(seed)) as frame:
            images=[frame(i,True) for i in range(4)]
            for i in range(4):
                for _ in range(5):
                    frame(i)
            times=measure(frame,[0,1,2,3],8,8)
            rows=[]
            for i,im in enumerate(images):
                err=im-ref
                if not np.isfinite(err).all():
                    raise ValueError('nonfinite')
                row=dict(mse=np.mean(err**2),bias=err.mean(),peak=abs(err).max(),
                         delta=float(abs(im-images[1]).max()),negative=int((im<0).any(axis=2).sum()),
                         gpu_ms=np.percentile(times[i],[50,95,99]).tolist())
                if args.shader99:
                    row['max_delta_base']=float(abs(im-images[0]).max())
                    row['different_pixels']=int(np.count_nonzero((im!=images[0]).any(axis=2)))
                rows.append(row)
                if seed==42:
                    display(im,args.out/f'{api}-{i}.png')
            if args.mars and seed==19:
                pilot_images=images
            if args.mars and seed==71:
                for row,x,y in zip(rows,pilot_images,images):
                    row['variance']=float(np.mean((x-y)**2)/2)
            results[seed]=rows
            print(api,seed,[(round(x['mse'],5),round(x['gpu_ms'][0],3),x['delta']) for x in rows],flush=True)
            (args.out/f'{api}.json').write_text(json.dumps(results,indent=2))
