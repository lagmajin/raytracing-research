"""Compare DXR albedo filters at equal spp, including finite-reference error."""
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


def render(exe,scene,out,spp,seed,mode,resident):
    cmd=[str(exe),str(scene),str(out),str(spp),str(seed),'2',
         '--camera-strata','--no-stats','--static-no-stats','--resident',str(resident)]
    if mode=='sampled': cmd.append('--stochastic-albedo')
    start=time.perf_counter()
    subprocess.run(cmd,check=True,capture_output=True)
    elapsed=1000*(time.perf_counter()-start)
    meta=json.loads(Path(str(out)+'.json').read_text())
    return read_pfm(out).astype(np.float64),meta,elapsed


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe',type=Path,default=ROOT/'build/rt_dxr.exe')
    p.add_argument('--out',type=Path,default=ROOT/'out/game/stochastic-dxr')
    p.add_argument('--width',type=int,default=64)
    p.add_argument('--spp',type=int,default=64)
    p.add_argument('--sampled-spp',type=int)
    p.add_argument('--reference-spp',type=int,default=4096)
    p.add_argument('--resident',type=int,default=5)
    p.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    p.add_argument('--texture',choices=('checker','flat'),default='checker')
    a=p.parse_args()
    if a.width<1 or a.spp<1 or (a.sampled_spp is not None and a.sampled_spp<1) or a.reference_spp<1 or a.resident<1 or len(set(a.seeds))!=len(a.seeds): p.error('invalid arguments')
    a.out.mkdir(parents=True,exist_ok=True)
    y,x=np.indices((128,128))
    color=np.empty((128,128,3),dtype=np.float32)
    color[:]=(.05,.15,.3) if a.texture=='checker' else (.475,.4,.2)
    if a.texture=='checker': color[((x//8+y//8)%2)>0]=(.9,.65,.1)
    with (a.out/'albedo.pfm').open('wb') as f:
        f.write(b'PF\n128 128\n-1.0\n')
        f.write(np.ascontiguousarray(color[::-1],dtype='<f4').tobytes())
    scene=a.out/'scene.rt'
    scene.write_text(f'''size {a.width} {a.width}
camera 0 0 4 0 0 0 0 1 0 36
material base diffuse .8 .8 .8
quad base -2 -2 0 4 0 0 0 4 0
env 1 1 1
albedo-map base albedo.pfm
''',encoding='ascii')
    # Average independent references; their difference measures reference noise.
    refs=[render(a.exe,scene,a.out/f'reference-{seed}.pfm',a.reference_spp,seed,'filtered',1)[0]
          for seed in (7919,7927)]
    reference=(refs[0]+refs[1])*.5
    rows=[]
    for seed in a.seeds:
        modes=['filtered','sampled']
        random.Random(seed).shuffle(modes)
        for order,mode in enumerate(modes):
            spp=(a.sampled_spp or a.spp) if mode=='sampled' else a.spp
            image,meta,wall=render(a.exe,scene,a.out/f'{mode}-{seed}.pfm',spp,seed,mode,a.resident)
            delta=image-reference
            rows.append({'seed':seed,'mode':mode,'order':order,'spp':spp,
                         'mse':float(np.mean(delta*delta)),
                         'signed_error':float(np.mean(delta)),
                         'gpu_dispatch_ms':meta['gpu_dispatch_ms'],
                         'gpu_resident_median_ms':statistics.median(sample[0] for sample in meta['resident_ms']) if meta['resident_ms'] else None,
                         'gpu_as_build_ms':meta['gpu_as_build_ms'],
                         'pso_ms':meta['pso_ms'],'process_wall_ms':wall,
                         'adapter':meta['adapter'],'resident_ms':meta['resident_ms']})
    result={'scene':a.texture,'width':a.width,'reference_spp_each':a.reference_spp,
            'reference_seeds':[7919,7927],
            'reference_pair_mse':float(np.mean((refs[0]-refs[1])**2)),
            'resident':a.resident,'rows':rows}
    (a.out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('reference_pair_mse',result['reference_pair_mse'])
    for mode in ('filtered','sampled'):
        group=[r for r in rows if r['mode']==mode]
        print(mode,'mse_median',statistics.median(r['mse'] for r in group),
              'gpu_resident_ms_median',statistics.median(r['gpu_resident_median_ms'] or r['gpu_dispatch_ms'] for r in group),
              'process_ms_median',statistics.median(r['process_wall_ms'] for r in group),flush=True)


if __name__=='__main__': main()
