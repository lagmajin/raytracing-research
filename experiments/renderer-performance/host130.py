"""Host submission stress test. Run after resident_retry130.py in the same directory."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
import psutil
from mis_live130 import session
from moving_policy130 import pose

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path)
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
for api in ('dxr','vulkan'):
    files=[args.out/f'{api}-{k}.bin' for k in ('base','wide','floor','uv')]
    with session(api,args,files,'host') as frame:
        process=psutil.Process(frame.pid)
        def cpu():
            t=process.cpu_times()
            return t.user+t.system
        results={1:[],16:[]}
        for b in range(10):
            for n in ([1,16] if b%2==0 else [16,1]):
                for _ in range(4):
                    frame(0,False,pose(-1.))
                poses=[pose(j/32-1) for j in range(64)]
                rows=[]
                before=cpu()
                start=time.perf_counter()
                for i in range(0,64,n):
                    rows.extend(frame.batch(0,poses[i:i+n]))
                wall=(time.perf_counter()-start)*1000/64
                work=(cpu()-before)*1000/64
                gpu,renderer=np.mean(rows,axis=0)
                assert gpu>0
                results[n].append(dict(wall=wall,gpu=gpu,renderer=renderer,cpu=work,other=wall-gpu))
        for n,records in results.items():
            print(api,n,{key:round(float(np.median([r[key] for r in records])),5) for key in records[0]},flush=True)
        (args.out/f'{api}-host.json').write_text(json.dumps(results,indent=2))
