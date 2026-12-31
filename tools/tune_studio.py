"""Calibrate offline Wavefront layouts. Only exact repeatable wins qualify."""
from pathlib import Path
from types import SimpleNamespace
import argparse,json,re,subprocess,tempfile,time
import numpy as np
from render import ROOT,command,read_pfm
from studio_profiles import BIN_LAYOUTS,CALIBRATION,history_file,history_route


def choose(rows):
    base=rows['base']['ms']
    valid=[m for m in CALIBRATION if m in rows and rows[m]['peak']==0 and len(base)>=2 and
           all(t<.98*r for t,r in zip(rows[m]['ms'],base,strict=True))]
    return min(valid,key=lambda m:np.median(rows[m]['ms']),default='base')


def tune(a):
    path=history_file(a)
    studio=a.scene.with_suffix('.wfl').exists()
    if not path or a.scene.suffix.lower()!='.rt':
        raise ValueError('Requires one detected NVIDIA GPU, default build and local .rt')
    modes=('base',*(BIN_LAYOUTS if studio else CALIBRATION))
    rows={m:dict(ms=[],wall=[],peak=0,rmse=0) for m in modes}
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(a.rounds):
            for m in modes[::1 if i%2==0 else -1]:
                film=Path(tmp)/f'{m}-{i}.pfm'
                opts=SimpleNamespace(**vars(a),profile='custom',route=m,build=None,guides=None)
                cmd,env=command(opts,film,studio)
                start=time.perf_counter()
                result=subprocess.run(cmd,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                wall=time.perf_counter()-start
                log=result.stdout.decode(errors='replace')
                if result.returncode:
                    raise RuntimeError(log[-1000:])
                key='gpu_dispatch_ms' if a.backend=='dxr' else 'workload_ms'
                ms=float(re.search(key+r'=([0-9.eE+-]+)',log).group(1))
                rgb=read_pfm(film)
                if not np.isfinite(rgb).all() or not 0<ms<float('inf'):
                    raise ValueError('invalid frame')
                if i==0 and m=='base': ref=rgb
                if rgb.shape!=ref.shape: raise ValueError('resolution mismatch')
                row=rows[m]
                row['ms'].append(ms)
                row['wall'].append(wall)
                row['peak']=max(row['peak'],float(abs(rgb-ref).max()))
                row['rmse']=max(row['rmse'],float(np.mean((rgb-ref)**2)**.5))
                print(a.backend,m,ms,row['rmse'],row['peak'],flush=True)
    if path!=history_file(a): raise RuntimeError('inputs changed')
    route=choose(rows)
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode='w') as stream:
        json.dump(dict(route=route,rows=rows),stream,indent=2)
    Path(stream.name).replace(path)
    assert history_route(a)==route
    print('selected',route,path.name)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene',type=Path)
    p.add_argument('--backend',choices=('dxr','vulkan'),required=True)
    p.add_argument('--rounds',type=int,default=2)
    p.add_argument('--depth',type=int,default=4)
    p.add_argument('--spp',type=int,default=4)
    a=p.parse_args()
    a.seed=42
    a.scene=a.scene.resolve(strict=True)
    if a.rounds<2: p.error('Use at least two rounds')
    tune(a)
