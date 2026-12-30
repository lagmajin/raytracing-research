"""Offline Ray Studio command comparisons. Launch separately for each profile."""
from pathlib import Path
from types import SimpleNamespace
import argparse, subprocess, re, time
import numpy as np
from render import ROOT,command,read_pfm

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profiles',nargs='+',default=['production','preview'])
    parser.add_argument('--rounds',type=int,default=1)
    parser.add_argument('--start',type=int,default=0,help='Resume at an existing round, preserving earlier controls')
    parser.add_argument('--spp',type=int,default=4)
    parser.add_argument('--out',type=Path,default=ROOT/'out/studio-ab')
    args=parser.parse_args()
    folder=args.out.resolve()
    folder.mkdir(parents=True,exist_ok=True)
    for api in ('dxr','vulkan'):
        for path in ('interiors/kitchen/kitchen.rt','classroom/room.rt','interiors/studio/normal.rt'):
            scene=ROOT/'out'/path
            for i in range(args.start,args.start+args.rounds):
                for profile in args.profiles[::(-1 if i%2 else 1)]:
                    prefix=f'{api}-{scene.stem}-{args.spp}'
                    f=folder/f'{prefix}-{profile}-{i}.pfm'
                    a=SimpleNamespace(scene=scene,backend=api,spp=args.spp,seed=42,depth=4,
                                      guides=None,build=None,profile=profile)
                    cmd,env=command(a,f,scene.with_suffix('.wfl').exists())
                    start=time.perf_counter()
                    with f.with_suffix('.log').open('w') as log:
                        subprocess.run(cmd,env=env,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,check=True)
                    wall=time.perf_counter()-start
                    key='gpu_dispatch_ms' if api=='dxr' else 'workload_ms'
                    ms=float(re.search(key+r'=([0-9.eE+-]+)',f.with_suffix('.log').read_text()).group(1))
                    a=read_pfm(f)
                    assert a.shape==(1080,1920,3) and np.isfinite(a).all()
                    b=read_pfm(folder/f'{prefix}-production-0.pfm')
                    if i:
                        np.testing.assert_array_equal(a,read_pfm(folder/f'{prefix}-{profile}-0.pfm'))
                    print(f.stem,ms,round(wall,3),np.sqrt(np.mean((a-b)**2)),abs(a-b).max(),flush=True)

if __name__=='__main__':
    main()
