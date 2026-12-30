"""Static Kitchen. Use idle dedicated builds from the repo root."""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from live_temporal import command
sys.path.insert(0,'tools')
from pfm import read_pfm

room = Path('out/interiors/kitchen')
full = '--full' in sys.argv
out = Path('out/grad130-warm' if '--warm' in sys.argv else 'out/grad130-full' if full else 'out/grad130')
out.mkdir(exist_ok=False)
for api in ('dxr','vulkan'):
    dx = api == 'dxr'
    build = Path('build-hybrid-preview-'+api)
    target = build / 'pathtrace.dxil.checker.local.policy'
    backup = out / 'original.policy'
    for i in ((0,1,2) if full else (0,1)):
        flags = ['-DRT_TRANSPORT_POLICY=1'] + ([f'-DRT_GRADIENT_BUDGET={i}'] if i else [])
        f = out / f'{api}{i}.bin'
        cmd = (['dxc','-T','cs_6_5','-E','main','-O3','-DRT_CHECKER=1','-DRT_LOCAL_CLOTH=1',
                *flags,'-Fo',f,'shaders/pathtrace.hlsl'] if dx else
               ['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,
                'shaders/nri_hybrid_direct_shadow.comp','-o',f])
        subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
    if dx:
        if backup.exists():
            raise RuntimeError('restore original.policy first')
        target.rename(backup)
    try:
        for run,i in enumerate([0,0,1,2,2,1,0] if full else [0,0,1,1,0]):
            shader=out / f'{api}{i}.bin'
            image=out / f'{api}-{run}.pfm'
            cmd=command(api,build,room,image,'--transport-policy' if dx else '--mis')
            if not full:
                cmd[1]=room/'small.rt'
            passes='48' if not run else '16'
            if dx:
                target.write_bytes(shader.read_bytes())
                cmd[3]='2'
                cmd+=['--batch-passes',passes,'--submit-passes','4']
            else:
                cmd[7]=shader
                cmd[cmd.index('--area-samples')+1]='4'
                cmd[cmd.index('--indirect-samples')+1]='2'
                cmd+=['--resident-frames',passes,'--direct-mode','full-ray']
            if run:
                cmd+=['--adaptive-error','0.12','--compact-active']
            else:
                cmd+=['--gpu-mean']
            start=time.perf_counter()
            p=subprocess.run(cmd,capture_output=True,text=True)
            elapsed=time.perf_counter()-start
            log=p.stdout+p.stderr
            image.with_suffix('.log').write_text(log)
            if p.returncode or 'policy disabled' in log:
                raise RuntimeError(log[-900:])
            a=read_pfm(image)
            if dx:
                d=json.loads(image.with_suffix('.pfm.json').read_text())
                assert d['transport_policy']
                ms=d['gpu_dispatch_ms']
                n=d['evaluated_pixel_passes']
            else:
                ms=float(re.search(r'workload_ms=([\d.]+)',log)[1])
                n=int(re.search(r'evaluated_pixel_passes=(\d+)',log)[1]) if run else int(passes)*a.shape[0]*a.shape[1]
            if not run:
                ref=a
            row=dict(api=api,run=run,gradient=i,ms=ms,pixel_passes=n,e2e_s=elapsed,
                     mse=float(np.mean((a-ref)**2)),max_abs=float(np.max(abs(a-ref))))
            print(json.dumps(row),flush=True)
            with (out/'data.jsonl').open('a') as stream:
                print(json.dumps(row),file=stream)
    finally:
        if dx:
            backup.replace(target)
