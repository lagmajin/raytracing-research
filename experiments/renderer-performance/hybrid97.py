"""Kitchen #97 raster primary visibility vs full traversal, same shader."""
import json
import subprocess
import time
from pathlib import Path
import numpy as np
from live_temporal import command,update
from mis_live130 import compile_one,read_pfm
from moving_policy130 import display

out=Path('out/hybrid97')
out.mkdir(exist_ok=True)
ref=read_pfm(Path('out/variance124/vulkan-307.pfm'))
shader=out/'probe.spv'
compile_one('vulkan',shader,['-DRT_TRIANGLE_QUERY=1','-DRT_MIS_BALANCE_256=256',
    '-DRT_MARS109=4','-DRT_TICKET119=42','-DRT_AREA_TEST_SEED=42','-DRT_WALK_TEST_SEED=42'])
rows=[]
for mode in ['full-ray','hybrid','hybrid','full-ray']:
    dst=out/f'{mode}.pfm'
    cmd=command('vulkan',Path('build-hybrid-preview-vulkan'),Path('out/interiors/kitchen'),dst,'--interactive')
    cmd[7]=shader
    cmd[cmd.index('--area-samples')+1]='4'
    cmd[cmd.index('--indirect-samples')+1]='2'
    cmd+=['--direct-mode',mode,'--mis','--triangle-queries']
    start=time.perf_counter()
    with subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        update(proc)
        startup=time.perf_counter()-start
        update(proc,'view 0 0 0')
        img=read_pfm(dst)
        if not rows:
            full=img.copy()
        display(img,out/f'{mode}.png')
        for _ in range(8):
            update(proc,'trace 0 0 0')
        row=dict(mode=mode,startup_s=startup,mse=float(np.mean((img-ref)**2)),
                 changed=int(np.any(img!=full,axis=2).sum()),peak=float(abs(img-full).max()))
        for label in ['static','moving']:
            times=[update(proc,f'trace {0 if label=="static" else (63-i)*.0005} 0 0')[:3] for i in range(64)]
            row[label]=np.percentile(times,[50,95],axis=0).tolist()
        print('quit',file=proc.stdin,flush=True)
        if proc.wait():
            raise RuntimeError(mode)
        rows.append(row)
        print(row,flush=True)
        (out/'results.json').write_text(json.dumps(rows,indent=2,allow_nan=False))
