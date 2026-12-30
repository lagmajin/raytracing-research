"""Kitchen pilot fit and held-out full-HD A/B. Run on exclusive experiment builds."""
from mis130_render import render
import json
import sys
import time
from pathlib import Path

import numpy as np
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
        return render(api,room,out,tag,flags,small)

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
