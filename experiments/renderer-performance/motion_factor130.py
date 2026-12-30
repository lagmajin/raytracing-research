"""Isolate the cost of switching from the cost of each resident shader."""
import argparse
import json
from pathlib import Path
import numpy as np
from mis_live130 import compile_one,session
from moving_policy130 import pose,display

parser=argparse.ArgumentParser()
parser.add_argument('out',type=Path)
parser.add_argument('--room',type=Path,default=Path('out/interiors/kitchen'))
parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
parser.add_argument('--route',action='store_true',help='Kitchen triangle-only secondary ray ablation')
parser.add_argument('--output-study',action='store_true')
parser.add_argument('--triangles',action='store_true')
args=parser.parse_args()
if args.triangles and (args.api!='vulkan' or not args.route):
    parser.error('--triangles needs --route --api vulkan')
if args.output_study and (args.api!='vulkan' or args.route):
    parser.error('--output-study needs --api vulkan without --route')
args.out.mkdir(exist_ok=False)
for api in (('vulkan','dxr') if args.api=='both' else [args.api]):
    files=[]
    if args.route and args.room.resolve()!=Path('out/interiors/kitchen').resolve():
        raise ValueError('Kitchen only')
    for i in range(4):
        files.append(args.out/f'{api}-{i}.bin')
        if args.output_study:
            flags=(['-DRT_NO_LIVE_RESOLVE=1'] if i&1 else [])+(['-DRT_NO_MOMENTS=1'] if i&2 else [])
        elif args.route:
            flags=['-DRT_MOTION_SINGLE=1'] if api=='dxr' else []
            if i&1:
                flags.append('-DRT_TRIANGLE_QUERY=1' if api=='dxr' or args.triangles else '-DRT_WRITE_SINGLE=1')
            if i&2:
                flags.append('-DRT_NO_LIVE_RESOLVE=1' if args.triangles else '-DRT_ROUTE_SECONDARY=1')
        else:
            flags=(['-DRT_DISTANCE_WITNESS=1'] if i&1 else [])+(['-DRT_MOTION_SINGLE=1'] if i&2 else [])
        compile_one(api,files[-1],flags)
    times=[[] for _ in files]
    with session(api,args,files,'fixed') as frame:
        checks=[]
        for t in (-1.,0.,.5,1.):
            ref=frame(0,True,pose(t))
            checks.append([float(np.max(abs(frame(i,True,pose(t))-ref))) for i in range(4)])
        if args.route:
            for i in range(4):
                display(frame(i,True,pose(1.)),args.out/f'{api}-{i}.png')
        for block in range(8):
            for i in (range(4) if block%2==0 else reversed(range(4))):
                for _ in range(4):
                    frame(i,False,pose(-1.))
                times[i].append([frame(i,False,pose(j/32-1)) for j in range(64)])
    print(api,checks,np.percentile(times,[50,95],axis=(1,2)),flush=True)
    (args.out/f'{api}.json').write_text(json.dumps(dict(max_abs=checks,times=times)))
