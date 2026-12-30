"""Kitchen 4 spp, launch from repo root with idle, dedicated experiment builds."""
import hashlib
import json
import subprocess
import time
from pathlib import Path
from live_temporal import command, update

out = Path('out/lane130')
out.mkdir(exist_ok=True)
data = out / 'data.jsonl'
if data.exists():
    raise FileExistsError('archive the previous lane130 directory before measuring again')
for api in ('dxr','vulkan'):
    dx = api == 'dxr'
    build = Path('build-hybrid-preview-'+api)
    variants = []
    for i in range(4):
        f = out / f'{api}{i}.bin'
        flags = ['-DRT_TRANSPORT_POLICY=1'] + ([f'-DRT_LANE_ORDER={i}'] if i else [])
        cmd = (['dxc','-T','cs_6_5','-E','main','-O3','-DRT_CHECKER=1','-DRT_LOCAL_CLOTH=1',
                *flags,'-Fo',f,'shaders/pathtrace.hlsl'] if dx else
               ['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,
                'shaders/nri_hybrid_direct_shadow.comp','-o',f])
        subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
        variants.append(f)
    target = build / 'pathtrace.dxil.checker.local.policy'
    backup = out / 'original.policy'
    if dx:
        if backup.exists():
            raise RuntimeError('restore previous policy before running')
        target.rename(backup)
    try:
        for run,i in enumerate([0,1,2,3,3,2,1,0]):
            image = out / f'{api}{run}.pfm'
            if image.exists():
                raise FileExistsError(image)
            cmd = command(api,build,Path('out/interiors/kitchen'),image,'--interactive')
            if dx:
                target.write_bytes(variants[i].read_bytes())
                cmd[3]='4'
                cmd.append('--transport-policy')
            else:
                cmd[7]=variants[i]
                for option in ('--area-samples','--indirect-samples'):
                    cmd[cmd.index(option)+1]='4'
                cmd += ['--shadow-segment','offset-origin','--mis']
            log = image.with_suffix('.log')
            start=time.perf_counter()
            with log.open('w') as err, subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE,stderr=err) as p:
                try:
                    update(p)
                    setup=time.perf_counter()-start
                    timings=[update(p,'trace 0 0 0')[0] for _ in range(36)]
                    update(p,'view 0 0 0')
                finally:
                    if p.poll() is None:
                        print('quit',file=p.stdin,flush=True)
            if p.returncode or 'policy disabled' in log.read_text():
                raise RuntimeError(log.read_text()[-500:])
            digest=hashlib.sha256(image.read_bytes()).hexdigest()
            if not run:
                reference=digest
            if digest != reference:
                raise ValueError(f'output changed in {api} run {run}')
            row=dict(api=api,run=run,order=i,setup_s=setup,sha256=digest,equal=digest==reference,
                     gpu_ms=timings[4:])
            print(json.dumps(row),flush=True)
            with data.open('a') as fp:
                print(json.dumps(row),file=fp)
    finally:
        if dx:
            backup.replace(target)
