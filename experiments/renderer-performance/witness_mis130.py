"""Kitchen pilot fit and held-out full-HD A/B. Run on exclusive experiment builds."""
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from live_temporal import command, update
sys.path.insert(0,'tools')
from pfm import read_pfm

room=Path('out/interiors/kitchen')
out=Path(sys.argv[1])
out.mkdir(exist_ok=False)
for folder in ('grad130','grad130-full'):
    for backend in ('dxr','vulkan'):
        refpath=Path('out')/folder/f'{backend}-0.pfm'
        if not refpath.is_file():
            raise FileNotFoundError(f'{refpath}: generate references with gradient_gpu130.py first')
for api in ('dxr','vulkan'):
    dx=api=='dxr'
    build=Path('build-hybrid-preview-'+api)
    target=build/'pathtrace.dxil.checker.local.policy'
    backup=out/'original.policy'

    def run(tag, flags, small=False):
        shader=out/f'{api}-{tag}.bin'
        image=shader.with_suffix('.pfm')
        flags=['-DRT_TRANSPORT_POLICY=1',*flags]
        if small and not dx:
            flags.append('-DRT_AREA_TEST_SEED=307')
        compile_cmd=(['dxc','-T','cs_6_5','-E','main','-O3','-DRT_CHECKER=1','-DRT_LOCAL_CLOTH=1',
                      *flags,'-Fo',shader,'shaders/pathtrace.hlsl'] if dx else
                     ['glslangValidator','-V','--target-env','vulkan1.2','-S','comp',*flags,
                      'shaders/nri_hybrid_direct_shadow.comp','-o',shader])
        subprocess.run(compile_cmd,check=True,stdout=subprocess.DEVNULL)
        cmd=command(api,build,room,image,'--interactive')
        if small:
            cmd[1]=room/'small.rt'
        if dx:
            target.write_bytes(shader.read_bytes())
            cmd[3]='2'
            if small:
                cmd[4]='307'
            cmd.append('--transport-policy')
        else:
            cmd[7]=shader
            cmd[cmd.index('--area-samples')+1]='4'
            cmd[cmd.index('--indirect-samples')+1]='2'
            cmd+=['--direct-mode','full-ray','--mis']
        log=image.with_suffix('.log')
        start=time.perf_counter()
        with log.open('w') as err, subprocess.Popen(cmd,text=True,stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,stderr=err) as proc:
            try:
                update(proc)
                ready=time.perf_counter()-start
                times=[update(proc,'trace 0 0 0')[0] for _ in range(2 if small else 29)]
                update(proc,'view 0 0 0')
            finally:
                if proc.poll() is None:
                    print('quit',file=proc.stdin,flush=True)
        if proc.returncode or 'policy disabled' in log.read_text():
            raise RuntimeError(log.read_text()[-500:])
        return read_pfm(image),ready,times[5:],hashlib.sha256(image.read_bytes()).hexdigest()

    if dx:
        target.rename(backup)
    try:
        start=time.perf_counter()
        ref=read_pfm(Path('out/grad130')/f'{api}-0.pfm')
        p=run('power',[],True)[0]
        b=run('balance',['-DRT_MIS_BALANCE_256=256'],True)[0]
        d=b-p
        t=np.sum((ref-p)*d)/max(1e-30,np.sum(d*d))
        coeff=int(round(np.clip(t,0,1)*256))
        fit=dict(api=api,raw=t,coeff=coeff,pilot_s=time.perf_counter()-start)
        (out/f'{api}-fit.json').write_text(json.dumps(fit))
        print(fit,flush=True)
        ref=read_pfm(Path('out/grad130-full')/f'{api}-0.pfm')
        variants={'base':[], 'cache':['-DRT_FORCE_WITNESS=1'],
                  'bound':['-DRT_DISTANCE_WITNESS=1'],
                  'mis':[f'-DRT_MIS_BALANCE_256={coeff}']}
        variants['both']=variants['bound']+variants['mis']
        hashes={}
        for j,name in enumerate(list(variants)+list(reversed(variants))):
            a,setup,times,digest=run(str(j)+'-'+name,variants[name])
            assert a.shape==ref.shape==(1080,1920,3)
            row=dict(api=api,mode=name,run=j,setup=setup,ms=times,sha256=digest,
                     coeff=coeff,mse=float(np.mean((a-ref)**2)),max_abs=float(np.max(abs(a-ref))))
            with (out/'data.jsonl').open('a') as f:
                print(json.dumps(row),file=f)
            print(api,name,np.median(times),row['mse'],digest[:10],flush=True)
            if hashes.setdefault(name,digest)!=digest:
                raise RuntimeError(f'non-repeatable {api} {name}')
        if hashes['cache']!=hashes['bound']:
            raise RuntimeError(f'{api} distance test changed output')
    finally:
        if dx:
            backup.replace(target)
