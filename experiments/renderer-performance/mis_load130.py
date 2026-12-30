"""Exercise resident selection while another process submits identical Kitchen frames."""
from pathlib import Path
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess
import sys
import threading
import mis_live130 as live

args=SimpleNamespace(room=Path('out/interiors/kitchen'),out=Path(sys.argv[1]))
args.out.mkdir(exist_ok=False)
gpu=subprocess.check_output(['nvidia-smi','--query-gpu=name,uuid,driver_version',
                             '--format=csv,noheader'],text=True).strip()
for api in ('dxr','vulkan'):
    folder=Path('out/live-profiles')/live.key_for(api,args.room,gpu+live.digest(Path(live.__file__)))
    p=live.profile(folder)
    if not p:
        raise RuntimeError('run mis_live130.py first')
    files=[folder/(n+'.bin') for n in live.names]
    stop=threading.Event()
    def compete():
        count=0
        while not stop.is_set():
            other(0)
            count+=1
        return count
    with live.session(api,args,files,'main') as frame, live.session(api,args,files[:2],'load') as other:
        for _ in range(16):
            frame(0)
            other(0)
        with ThreadPoolExecutor(max_workers=1) as pool:
            job=pool.submit(compete)
            def step(slot):
                if len(steps)==12*12:
                    stop.set()
                steps.append(slot)
                return frame(slot)
            steps=[]
            try:
                current,history=live.monitor(step,p,32)
            finally:
                stop.set()
            count=job.result()
        result=dict(api=api,start=p['selected'],end=current,load_frames=count,history=history)
        (args.out/f'{api}.json').write_text(json.dumps(result))
        print(api,count,current,[(j,r['selected'],r['decision_ms']) for j,r in enumerate(history) if 'selected' in r],flush=True)
