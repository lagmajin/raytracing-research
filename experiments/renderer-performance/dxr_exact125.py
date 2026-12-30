"""DXR Kitchen only. Select an exact-output shader for repeated fixed-view draws."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from mis_live130 import compile_one, measure, select, session

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
parser.add_argument('--seed',type=int,default=42)
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.out.mkdir(exist_ok=False)
start=time.perf_counter()
files=[args.out/f'{name}.bin' for name in ('baseline','zero')]
for i,path in enumerate(files):
    compile_one('dxr',path,['-DRT_TRIANGLE_QUERY=1']+(['-DRT_OPSR_256=0'] if i else []))
with session('dxr',args,files,'selected') as frame:
    reference=frame(0,True).copy()
    if not np.isfinite(reference).all():
        raise ValueError('invalid baseline')
    eligible=np.array_equal(reference,frame(1,True))
    pilot=measure(frame,[0,1],6,8)
    slot=select(pilot,[1],0) if eligible else 0
    ready=time.perf_counter()-start
    validation=measure(frame,[0,1],10,12)
    if slot and not select(validation,[1],0):
        slot=0
    if not np.array_equal(reference,frame(slot,True)):
        raise ValueError('final image mismatch')
    result=dict(seed=args.seed,exact=eligible,shader=files[slot].name,
                through_pilot_s=ready,total_s=time.perf_counter()-start,
                gpu_ms=[np.percentile(validation[i],[50,95]).tolist() for i in (0,1)],
                pilot=pilot,validation=validation)
    (args.out/'selection.json').write_text(json.dumps(result,indent=2))
    print(result['shader'],result['gpu_ms'],ready)
