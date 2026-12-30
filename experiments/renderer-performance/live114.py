"""Temporal history smoke test, camera translation then pause at reference pose."""
from pathlib import Path
import subprocess
import json
import numpy as np
from live_temporal import command, update
from mis_live130 import read_pfm
from moving_policy130 import display

out = Path('out/live114')
out.mkdir(exist_ok=True)
results = {}
for api in ['dxr','vulkan']:
    ref = read_pfm(Path(f'out/variance124/{api}-307.pfm'))
    for variant in [0,2]:
        key = f'{api}-{variant}'
        dst = out/f'{key}.pfm'
        cmd = command(api,Path('build-hybrid-preview-'+api),Path('out/interiors/kitchen'),
                      dst,'--temporal-view')
        if api == 'dxr':
            if variant:
                cmd[-1] = '--svgf-view'
        else:
            cmd[7] = out/f'{key}.spv'
            subprocess.run(['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',
                            *(['-DRT_VGF=2'] if variant else []),'shaders/nri_hybrid_direct_shadow.comp',
                            '-o',cmd[7]],check=True)
        with subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            update(proc)
            for _ in range(5):
                update(proc,'trace 0.04 0 0')
            times = [update(proc,f'trace {0.04*(64-i)/64} 0 0')[0] for i in range(64)]
            result = dict(moving_ms=np.percentile(times,[50,95,99]).tolist())
            for label in ['arrival','paused']:
                if label=='paused':
                    for _ in range(31):
                        update(proc,'trace 0 0 0')
                update(proc,'view 0 0 0')
                im = read_pfm(dst)
                result[label] = float(np.mean((im-ref)**2))
                display(im,out/f'{key}-{label}.png')
            print('quit',file=proc.stdin,flush=True)
            if proc.wait():
                raise RuntimeError(key)
        results[key] = result
        print(key,result,flush=True)
        (out/'live.json').write_text(json.dumps(results,indent=2,allow_nan=False))
