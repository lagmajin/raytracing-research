"""Matched fresh-process checks with no persistent scene cache. Run at the repository root."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time

from PIL import Image
import authored


def trial(scene, mode, index, folder):
    path = folder / f'{scene}-{mode}-{index}'
    authored.root = path
    path.mkdir(parents=True, exist_ok=True)
    os.environ.pop('RT_FAST_LOAD', None)
    if mode == 'fast':
        os.environ['RT_FAST_LOAD'] = '1'
    env = {k:v for k,v in os.environ.items() if not k.startswith('RT_STUDIO_')}
    env['RT_STARTUP_PROFILE'] = '1'
    if scene == 'junkshop':
        env.update(RT_STUDIO_NATIVE='1', RT_STUDIO_INDIRECT='1', RT_STUDIO_LUT='1',
                   RT_STUDIO_GLASS='1', RT_STUDIO_NORMAL='1', RT_STUDIO_NTC='quality')
    cmd = authored.job(scene, 'custom')
    pfm = path/f'{scene}-custom.pfm'
    t = time.perf_counter()
    proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    elapsed = (time.perf_counter()-t)*1000
    (path/'run.log').write_bytes(proc.stdout)
    proc.check_returncode()
    log = proc.stdout.decode(errors='replace')
    row = {k:float(v) for k,v in re.findall(r'(startup_\w+_ms|gpu_as_build_ms|gpu_dispatch_ms|workload_ms|vk_compute_ms)=([\d.]+)', log)}
    if 'startup_scene_ms' not in row:
        raise RuntimeError('Rebuild both renderers with startup instrumentation')
    if scene == 'kitchen':
        stats = json.loads(pfm.with_suffix('.pfm.json').read_text())
        for key in ('pso_ms','geometry_ms','triangle_upload_ms'):
            row[key]=stats[key]
    row['process_ms']=round(elapsed,3)
    row['sha256']=hashlib.sha256(pfm.read_bytes()).hexdigest()
    if scene=='classroom':
        with Image.open(pfm.with_suffix('.png')) as im:
            row['rgb_sha256']=hashlib.sha256(im.convert('RGB').tobytes()).hexdigest()
    return row


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('scenes', nargs='+', choices=list(authored.sources))
    parser.add_argument('--pairs', type=int, default=3)
    parser.add_argument('--references', action='store_true', help='also time native and ported engines')
    args=parser.parse_args()
    for name in args.scenes:
        runs={'base':[], 'fast':[]}
        for i in range(args.pairs):
            for mode in (('base','fast') if i%2==0 else ('fast','base')):
                row=trial(name,mode,i,args.folder)
                runs[mode].append(row)
                print(name,mode,row,flush=True)
                (args.folder/f'{name}.json').write_text(json.dumps(runs,indent=2)+'\n')
                for field in ('sha256','rgb_sha256'):
                    if row.get(field)!=runs['base'][0].get(field):
                        sys.exit(f'{name}: {field} changed')
        print(name,{k:statistics.median(r['process_ms'] for r in v) for k,v in runs.items()})
        if args.references:
            path=args.folder/name
            path.mkdir(exist_ok=True)
            authored.root=path
            native=authored.job(name,'native')
            script='experiments/parity/render_port.py'
            port=([os.environ['BLENDER'],'-b','-Y','--factory-startup','--python-exit-code','1','-P',script,'--',name]
                  if name=='kitchen' else [os.environ['MITSUBA_PY'],script,name])
            timings={'native':[], 'port':[]}
            for i in range(args.pairs):
                for role in (('native','port') if i%2==0 else ('port','native')):
                    with (path/f'{role}-{i}.log').open('w') as log:
                        start=time.perf_counter()
                        subprocess.run(native if role=='native' else port,check=True,stdout=log,stderr=subprocess.STDOUT)
                        timings[role].append(round((time.perf_counter()-start)*1000,3))
            (args.folder/f'{name}-references.json').write_text(json.dumps(timings,indent=2)+'\n')
