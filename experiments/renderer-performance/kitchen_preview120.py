"""Opt-in Kitchen focus preview. Select only within the same preview budget."""
import argparse
import json
from pathlib import Path
import numpy as np
from mis_live130 import compile_one, session, measure, select
from moving_policy130 import display

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--api',choices=['dxr','vulkan','both'],default='both')
parser.add_argument('--focus',type=int,choices=range(10,91),default=50,metavar='10..90')
parser.add_argument('--guided',action='store_true',
                    help='Use the frozen Kitchen -Z mixture for full and focus rendering')
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
args.seed=151
args.out.mkdir(exist_ok=False)
for api in (['dxr','vulkan'] if args.api=='both' else [args.api]):
    common=['-DRT_TRIANGLE_QUERY=1']
    if api=='vulkan':
        common+=['-DRT_AREA_TEST_SEED=151','-DRT_WALK_TEST_SEED=151']
    if args.guided:
        common.append('-DRT_GUIDE119=1')
    focus=[f'-DRT_FOCUS120={args.focus}']
    extra=['-DRT_OPSR_256=0'] if api=='dxr' else ['-DRT_ROOM_STRIP=32u']
    files=[]
    for i,flags in enumerate(([],focus,focus+extra,extra)):
        path=args.out/f'{api}-{i}.bin'
        compile_one(api,path,common+flags)
        files.append(path)
    with session(api,args,files,'selected') as frame:
        images=[frame(i,True).copy() for i in range(4)]
        if not all(np.isfinite(x).all() for x in images):
            raise ValueError('nonfinite image')
        y,x=np.ogrid[:1080,:1920]
        mask=((x+.5)/1920-args.focus/100)**2+((y+.5)/1080-.5)**2<.08999
        if not np.array_equal(images[0][mask],images[1][mask]):
            raise ValueError('focus drift')
        for i in range(4):
            for _ in range(4):
                frame(i)
        blocks=measure(frame,[3,2,1,0],10,12)
        selected=[]
        for base,opt in [(0,3),(1,2)]:
            eligible=[opt] if np.array_equal(images[base],images[opt]) else []
            selected.append(select(blocks,eligible,base))
        for i,label in enumerate(('full','focus')):
            image=frame(selected[i],True)
            if not np.array_equal(image,images[i]):
                raise ValueError('unstable selected image')
            display(image,args.out/f'{api}-{label}.png')
        result=dict(focus=args.focus,guided=args.guided,selected=selected,
                    equal=[np.array_equal(images[i],images[3-i]) for i in (0,1)],
                    gpu_ms=[np.percentile(blocks[i],[50,95,99]).tolist() for i in range(4)])
        print(api,result,flush=True)
        (args.out/f'{api}.json').write_text(json.dumps(result,indent=2))
