"""Serial, fresh-process timing. Run after prepare.py for all three scenes."""
import json
import os
import re
from pathlib import Path
import subprocess
import time

for name in ['kitchen','classroom','junkshop']:
    root = Path('out/parity')/name
    script = 'experiments/parity/render.py'
    commands = {
        'dxr':['build-hybrid-preview-dxr/Release/rt_dxr.exe',root/'scene.rt',root/'dxr.pfm','8','42','2','--compact-mesh','--no-stats'],
        'cycles':[os.environ['BLENDER'],'-b','-Y','--factory-startup','--python-exit-code','1','-P',script,'--',root,'cycles','8'],
        'mi':[os.environ['MITSUBA_PY'],script,root,'mi','8']
    }
    times = {key:[] for key in commands}
    subprocess.run(commands['mi'][:-1]+['256'],check=True)
    order = list(commands)
    counters = dict(dispatch_ms=[],as_build_ms=[])
    for i in range(3):
        for key in order[i:]+order[:i]:
            start = time.perf_counter()
            result = subprocess.run(commands[key],check=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            times[key].append(round(time.perf_counter()-start,4))
            log = result.stdout.decode(errors='replace')
            (root/f'{key}-{i}.log').write_text(log,encoding='utf-8')
            if key == 'dxr':
                for field in counters:
                    counters[field].append(float(re.search(r'gpu_'+field+r'=([0-9.eE+-]+)', log)[1]))
            print(name,key,times[key],flush=True)
    (root/'gpu.json').write_text(json.dumps(counters))
    (root/'times.json').write_text(json.dumps(times))
