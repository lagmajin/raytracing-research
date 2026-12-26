"""Fixed-sample CPU tile allocation experiment using independent pilot renders."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def render(exe,scene,out,spp,seed,depth,budget=None):
    args=[str(exe),str(scene),str(out),str(spp),str(seed),str(depth),
          '--guard-cv','--path-sobol','--camera-sobol','--single8']
    if budget is not None: args += ['--sample-budget',str(budget)]
    start=time.perf_counter()
    result=subprocess.run(args,capture_output=True,text=True)
    elapsed=time.perf_counter()-start
    if result.returncode: raise RuntimeError(result.stderr)
    return read_pfm(out),elapsed


def allocation(pilot,mean,tile):
    _,h,w,_=pilot.shape
    if h%tile or w%tile: raise ValueError('image dimensions must be divisible by tile')
    scores=np.var(pilot,axis=0,ddof=1).mean(axis=2).reshape(h//tile,tile,w//tile,tile).mean(axis=(1,3))**.5
    scores=scores.ravel()
    if not np.any(scores): scores=np.ones_like(scores)
    remaining=len(scores)*(mean-1)
    exact=remaining*scores/scores.sum()
    n=np.floor(exact).astype(int)+1
    if n.max()>255: raise ValueError('tile budget exceeds byte limit')
    left=len(scores)*mean-int(n.sum())
    for i in np.argsort(-(exact-np.floor(exact)),kind='stable')[:left]: n[i]+=1
    if n.max()>255: raise ValueError('tile budget exceeds byte limit')
    return np.repeat(np.repeat(n.reshape(h//tile,w//tile),tile,axis=0),tile,axis=1).astype(np.uint8)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_render.exe')
    p.add_argument('--scene',type=Path,default=ROOT/'scenes/cornell.rt')
    p.add_argument('--trials',type=int,default=3)
    p.add_argument('--reference-spp',type=int,default=256)
    p.add_argument('--mean-spp',type=int,default=8)
    p.add_argument('--tile',type=int,default=8)
    p.add_argument('--depth',type=int,default=4)
    a=p.parse_args()
    if a.trials<1 or not 1<=a.mean_spp<=251 or not 1<=a.reference_spp<=256 or a.tile<1: p.error('invalid arguments')
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        ref,ref_time=render(a.exe,a.scene,d/'reference.pfm',a.reference_spp,987654321,a.depth)
        records=[]
        for trial in range(a.trials):
            pilots=[]; pilot_time=0
            for k in range(4):
                img,t=render(a.exe,a.scene,d/f'pilot{k}.pfm',1,100000+trial*10+k,a.depth)
                pilots.append(img); pilot_time+=t
            start=time.perf_counter()
            budget=allocation(np.stack(pilots),a.mean_spp,a.tile)
            budget_path=d/'budget.raw'; budget_path.write_bytes(budget.tobytes())
            allocation_time=time.perf_counter()-start
            uniform,t0=render(a.exe,a.scene,d/'uniform.pfm',a.mean_spp,200000+trial,a.depth)
            adaptive,t1=render(a.exe,a.scene,d/'adaptive.pfm',a.mean_spp,200000+trial,a.depth,budget_path)
            uniform_full,t2=render(a.exe,a.scene,d/'uniform-full.pfm',a.mean_spp+4,300000+trial,a.depth)
            per=[]
            for img in (uniform,adaptive,uniform_full):
                squared=(img-ref)**2
                h,w=budget.shape
                tile_errors=squared.mean(axis=2).reshape(h//a.tile,a.tile,w//a.tile,a.tile).mean(axis=(1,3))
                per.append({'mse':float(squared.mean()),'worst_tile_mse':float(tile_errors.max()),
                            'mean_signed_error':float((img-ref).mean())})
            records.append({'pilot_s':pilot_time,'allocation_s':allocation_time,
                'uniform_s_including_pilot':pilot_time+t0,'adaptive_s_including_pilot':pilot_time+allocation_time+t1,
                'uniform_full_s':t2,'uniform':per[0],'adaptive':per[1],'uniform_full':per[2], 'budget_min':int(budget.min()),'budget_max':int(budget.max()),
                'samples_each':int(budget.size*(4+a.mean_spp))})
        print(json.dumps({'scene':str(a.scene),'reference_spp':a.reference_spp,'reference_s':ref_time,
                          'mean_spp':a.mean_spp,'pilot_spp':4,'tile':a.tile,'trials':records},indent=2))


if __name__=='__main__': main()
