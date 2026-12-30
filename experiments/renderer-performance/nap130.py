"""Compare CPU usage and frame latency with and without Vulkan fence naps."""
import argparse
import json
import os
from pathlib import Path
import time

import numpy as np
import psutil
from mis_live130 import session
from moving_policy130 import pose

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('out',type=Path,help='resident_retry130.py output directory')
args=parser.parse_args()
args.room=Path('out/interiors/kitchen')
args.triangles=True
files=[args.out/f'vulkan-{k}.bin' for k in ('base','wide','floor','uv')]
results=[]
reference=None
for idx,enabled in enumerate((0,1,1,0)):
    os.environ['RT_VK_RESIDENT_NAP']=str(enabled)
    with session('vulkan',args,files,'nap') as frame:
        proc=psutil.Process(frame.pid)
        def cpu():
            t=proc.cpu_times()
            return t.user+t.system
        for j in range(12):
            frame(0,False,pose(-1.))
        rows=[]
        args.observe=lambda *v:rows.append(v)
        start=cpu()
        for b in range(4):
            for j in range(64):
                frame(0,False,pose(j/32-1))
        work=(cpu()-start)*1000/len(rows)
        args.observe=None
        image=frame(0,True,pose(0.))
        if reference is None:
            reference=image.copy()
        assert np.array_equal(reference,image)
        gpu,renderer,wall=np.array(rows).T
        result=dict(enabled=enabled,cpu_ms=work,gpu_ms=np.median(gpu),
                    wall_ms=np.median(wall),p95_ms=np.percentile(wall,95),
                    mean_ms=wall.mean())
        print(result,flush=True)
        results.append(result)
(args.out/'nap.json').write_text(json.dumps(results,indent=2))
