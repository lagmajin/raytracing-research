"""Compare CPU texture sampling paths against an independent high-spp image."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm


def draw(exe,scene,out,spp,seed,stochastic):
    cmd=[str(exe),str(scene),str(out),str(spp),str(seed),'2','--camera-strata','--workers','1']
    if stochastic: cmd.append('--stochastic-albedo')
    start=time.perf_counter()
    subprocess.run(cmd,check=True,capture_output=True)
    process_ms=(time.perf_counter()-start)*1000
    meta=json.loads(Path(str(out)+'.json').read_text())
    return read_pfm(out),meta,process_ms


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=Path('build/rt_render.exe'))
    p.add_argument('--before',type=Path)
    p.add_argument('--out',type=Path,default=Path('out/game/stochastic-albedo'))
    p.add_argument('--width',type=int,default=64)
    p.add_argument('--spp',type=int,default=16)
    p.add_argument('--sampled-spp',type=int,help='compare a different sampled-mode budget for equal-error studies')
    p.add_argument('--reference-spp',type=int,default=1024)
    p.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    p.add_argument('--texture',choices=('checker','flat'),default='checker')
    a=p.parse_args()
    if a.width<1 or a.spp<1 or (a.sampled_spp is not None and a.sampled_spp<1) or a.reference_spp<1 or not a.seeds or len(set(a.seeds))!=len(a.seeds): p.error('invalid sizes or seeds')
    a.out.mkdir(parents=True,exist_ok=True)
    y,x=np.indices((128,128))
    checker=((x//8+y//8)%2).astype(np.float32)
    rgb=np.zeros((128,128,3),dtype=np.float32)
    if a.texture=='checker':
        rgb[:]=(.05,.15,.3)
        rgb[checker>0]=(.9,.65,.1)
    else: rgb[:]=(.475,.4,.2)
    with (a.out/'albedo.pfm').open('wb') as f:
        f.write(b'PF\n128 128\n-1.0\n'); f.write(np.ascontiguousarray(rgb[::-1],dtype='<f4').tobytes())
    scene=a.out/'scene.rt'
    scene.write_text(f'''size {a.width} {a.width}
camera 0 0 4 0 0 0 0 1 0 36
material base diffuse .8 .8 .8
quad base -2 -2 0 4 0 0 0 4 0
env 1 1 1
albedo-map base albedo.pfm
''',encoding='ascii')
    reference,refmeta,_=draw(a.exe,scene,a.out/'reference.pfm',a.reference_spp,7919,False)
    rows=[]
    for seed in a.seeds:
        modes=['filtered','sampled']+(['before'] if a.before else [])
        random.Random(seed).shuffle(modes)
        images={}
        for rank,mode in enumerate(modes):
            mode_spp=(a.sampled_spp or a.spp) if mode=='sampled' else a.spp
            image,meta,process_ms=draw(a.before if mode=='before' else a.exe,scene,a.out/(mode+'.pfm'),mode_spp,seed,mode=='sampled')
            images[mode]=image
            delta=image-reference
            rows.append({'seed':seed,'mode':mode,'spp':mode_spp,'rank':rank,'render_ms':meta['render_ms'],
                         'process_ms':process_ms,'mse':float(np.mean(delta*delta)),
                         'primary_rays':meta['primary_rays'],'bounce_rays':meta['bounce_rays']})
        if a.before and not np.array_equal(images['filtered'],images['before']):
            raise RuntimeError('default image changed compared with the previous renderer')
    results={'scene':f'{a.texture} albedo, constant environment, diffuse plane', 'width':a.width,'spp':a.spp,'sampled_spp':a.sampled_spp or a.spp,
             'reference_spp':a.reference_spp,'reference_seed':7919,'reference_method':'trilinear',
             'reference_render_ms':refmeta['render_ms'],'rows':rows}
    (a.out/'report.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    for mode in ('before','filtered','sampled'):
        data=[r for r in rows if r['mode']==mode]
        if data: print(mode,'render_ms',statistics.median(r['render_ms'] for r in data),
                       'mse',statistics.median(r['mse'] for r in data),flush=True)


if __name__=='__main__': main()
