"""Kitchen-only resident attribution. CPU and GPU intervals overlap."""
import argparse
import json
import time
from pathlib import Path
import numpy as np
from mis_live130 import compile_one,session,select
from moving_policy130 import pose

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
parser.add_argument('--blocks',type=int,default=8)
parser.add_argument('--vk-strips',action='store_true',help='Tune 8x8 workgroup strip widths in Vulkan only')
parser.add_argument('--vk-combined',action='store_true',help='Compare balance and strip scheduling in reverse order')
args=parser.parse_args()
if args.vk_strips or args.vk_combined:
    args.api='vulkan'
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.out.mkdir(exist_ok=False)
for api in (['dxr','vulkan'] if args.api=='both' else [args.api]):
    common=['-DRT_TRIANGLE_QUERY=1']
    if api=='dxr':
        common+=['-DRT_MOTION_SINGLE=1']
    route=['-DRT_ROUTE_SECONDARY=1']
    variants={'base':[], 'wide':route, 'floor':route+['-DRT_FLOOR_ONLY=1'], 'uv':['-DRT_KITCHEN_UV=1']}
    if args.vk_strips or args.vk_combined:
        variants={'base':[],**{str(w):[f'-DRT_ROOM_STRIP={w}u'] for w in (8,16,32)}}
    if args.vk_combined:
        strip=['-DRT_ROOM_STRIP=32u']
        balance=['-DRT_MIS_BALANCE_256=256']
        variants={'combined':strip+balance,'balance':balance,'32':strip,'base':[]}
    files=[]
    for key,flags in variants.items():
        files.append(args.out/f'{api}-{key}.bin')
        compile_one(api,files[-1],common+flags)
    errors=[]
    timings={k:[] for k in variants}
    start=time.perf_counter()
    with session(api,args,files,'resident') as frame:
        ready=time.perf_counter()-start
        for t in (-1.,0.,.5,1.):
            ref=frame(list(variants).index("base"),True,pose(t))
            assert ref.shape==(1080,1920,3) and np.isfinite(ref).all()
            errors.append([float(np.max(np.abs(frame(i,True,pose(t))-ref))) for i,k in enumerate(variants) if k!="base"])
        print(api,ready,errors,flush=True)
        for block in range(args.blocks):
            for k in range(4):
                i=(block+k if block%2==0 else block-k)%4
                args.observe=None
                for _ in range(3):
                    frame(i,False,pose(-1.))
                records=[]
                args.observe=lambda *v:records.append(v)
                for j in range(32):
                    frame(i,False,pose(j/16-1))
                timings[list(variants)[i]].append(records)
    result=dict(ready_seconds=ready,flags=common,variants=variants,max_abs=errors,
                fields=['gpu_ms','renderer_wall_ms','roundtrip_ms'],timings=timings)
    if args.vk_strips or args.vk_combined:
        eligible=[key for i,key in enumerate(k for k in variants if k!="base") if all(row[i]==0 for row in errors)]
        blocks={k:np.array(v)[:,:,0] for k,v in timings.items()}
        result['selected']=select(blocks,eligible,'base')
        print(result['selected'],flush=True)
    (args.out/f'{api}.json').write_text(json.dumps(result))
    for key,blocks in timings.items():
        v=np.array(blocks).reshape(-1,3)
        print(api,key,np.percentile(v,[50,95],axis=0),np.median(v[:,2]-v[:,0]),flush=True)
