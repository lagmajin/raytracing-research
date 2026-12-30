"""Isolate the cost of switching from the cost of each resident shader."""
import argparse
import json
from pathlib import Path
import numpy as np
from mis_live130 import compile_one,session
from moving_policy130 import pose

parser=argparse.ArgumentParser()
parser.add_argument('out',type=Path)
parser.add_argument('--room',type=Path,default=Path('out/interiors/kitchen'))
parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
args=parser.parse_args()
args.out.mkdir(exist_ok=False)
for api in (('vulkan','dxr') if args.api=='both' else [args.api]):
    files=[]
    for i in range(4):
        files.append(args.out/f'{api}-{i}.bin')
        compile_one(api,files[-1],(['-DRT_DISTANCE_WITNESS=1'] if i&1 else [])+
                    (['-DRT_MOTION_SINGLE=1'] if i&2 else []))
    times=[[] for _ in files]
    with session(api,args,files,'fixed') as frame:
        checks=[]
        for t in (-1.,0.,.5,1.):
            ref=frame(0,True,pose(t))
            checks.append([float(np.max(abs(frame(i,True,pose(t))-ref))) for i in range(4)])
        for block in range(8):
            for i in (range(4) if block%2==0 else reversed(range(4))):
                for _ in range(4):
                    frame(i,False,pose(-1.))
                times[i].append([frame(i,False,pose(j/32-1)) for j in range(64)])
    print(api,checks,np.percentile(times,[50,95],axis=(1,2)),flush=True)
    (args.out/f'{api}.json').write_text(json.dumps(dict(max_abs=checks,times=times)))
