"""Time secondary ports separately from the native pair."""
import json
import os
from pathlib import Path
import subprocess
import time

root=Path('out/authored')
for name in ('kitchen','classroom','junkshop'):
    script='experiments/parity/render_port.py'
    if name=='kitchen':
        cmd=[os.environ['BLENDER'],'-b','-Y','--factory-startup','--python-exit-code','1','-P',script,'--',name]
    else:
        cmd=[os.environ['MITSUBA_PY'],script,name]
    times=[]
    for i in range(3):
        with (root/f'{name}-port-{i}.log').open('w') as log:
            start=time.perf_counter()
            subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT,check=True)
            times.append(round(time.perf_counter()-start,4))
    (root/f'{name}-port.json').write_text(json.dumps(times))
    print(name,times,flush=True)
