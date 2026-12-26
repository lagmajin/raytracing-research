"""Compare environment mixture shares against one finite reference image."""
import argparse
import json
import random
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

import numpy as np
from pfm import read_pfm


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu',type=Path,required=True)
    parser.add_argument('--dxr',type=Path,required=True)
    parser.add_argument('--scene',type=Path,required=True)
    parser.add_argument('--reference',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--spp',type=int,default=16)
    parser.add_argument('--depth',type=int,default=4)
    parser.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    parser.add_argument('--shares',type=float,nargs='+',default=[.001,.1,1.])
    args=parser.parse_args()
    if (args.spp<1 or args.depth<1 or not args.seeds or len(set(args.seeds))!=len(args.seeds) or
        not args.shares or len(set(args.shares))!=len(args.shares) or
        any(not np.isfinite(s) or not 1e-6<=s<=1 for s in args.shares)):
        parser.error('invalid samples, depth, seeds or mixture shares')
    if args.output.exists(): parser.error('output exists')
    cpu,dxr,scene,reference=(p.resolve(strict=True) for p in (args.cpu,args.dxr,args.scene,args.reference))
    ref=read_pfm(reference); rows=[]
    with tempfile.TemporaryDirectory(prefix='rt-env-mixture-') as folder:
        folder=Path(folder)
        for backend,exe in (('cpu',cpu),('dxr',dxr)):
            for seed in args.seeds:
                shares=list(args.shares); random.Random(seed).shuffle(shares)
                for i,share in enumerate(shares):
                    out=folder/f'{backend}-{seed}-{i}.pfm'
                    command=[str(exe),str(scene),str(out),str(args.spp),str(seed),str(args.depth),
                             '--env-nee','--env-uniform-share',str(share)]
                    if backend=='dxr': command+=['--no-stats']
                    start=time.perf_counter(); result=subprocess.run(command,capture_output=True,text=True)
                    process_ms=1000*(time.perf_counter()-start)
                    if result.returncode: raise ValueError(result.stderr.strip())
                    image=read_pfm(out)
                    if image.shape!=ref.shape: raise ValueError('reference dimensions differ')
                    meta=json.loads(Path(str(out)+'.json').read_text(encoding='utf-8'))
                    rows.append({'backend':backend,'seed':seed,'share':share,
                                 'process_ms':process_ms,'render_ms':meta['gpu_dispatch_ms' if backend=='dxr' else 'render_ms'],
                                 'mse':float(np.mean((image-ref)**2))})
    report={'scene':scene.name,'reference':reference.name,'reference_note':'finite independently rendered reference',
            'spp':args.spp,'depth':args.depth,'seeds':args.seeds,'shares':args.shares,'rows':rows}
    with args.output.open('x',encoding='utf-8') as stream: json.dump(report,stream,indent=2,allow_nan=False); stream.write('\n')
    for backend in ('cpu','dxr'):
        for share in args.shares:
            group=[r for r in rows if r['backend']==backend and r['share']==share]
            print(backend,share,'MSE',round(statistics.median(r['mse'] for r in group),6),
                  'render_ms',round(statistics.median(r['render_ms'] for r in group),6))


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError,json.JSONDecodeError) as exc:
        raise SystemExit(f'bench_environment_mixture: {exc}')
