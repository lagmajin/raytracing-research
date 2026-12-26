"""Compare normal prefiltering to four-normal shading, with CPU or DXR."""
import argparse
import json
from pathlib import Path
import random
import statistics
import struct
import subprocess
import sys
import time

import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'tools'))
from pfm import read_pfm

NORMALS=[(.2,.5,.9),(.8,.5,.9),(.5,.2,.9),(.5,.8,.9)]


def write_map(path,normals,w,h):
    values=[c for n in normals for c in n]
    path.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode('ascii')+
                     struct.pack('<'+str(len(values))+'f',*values))


def render(exe,scene,out,spp,seed,backend,stochastic,resident):
    flags=['--camera-iid']
    if backend=='dxr': flags+=['--no-stats','--static-no-stats','--resident',str(resident)]
    else: flags+=['--workers','1']
    if stochastic: flags.append('--stochastic-normal')
    start=time.perf_counter()
    subprocess.run([str(exe),str(scene),str(out),str(spp),str(seed),'2',*flags],
                   check=True,capture_output=True)
    wall=(time.perf_counter()-start)*1000
    meta=json.loads(Path(str(out)+'.json').read_text())
    return read_pfm(out).astype(np.float64),meta,wall


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',choices=('cpu','dxr'),default='cpu')
    p.add_argument('--exe',type=Path)
    p.add_argument('--out',type=Path,default=ROOT/'out/game/stochastic-normal')
    p.add_argument('--width',type=int,default=32)
    p.add_argument('--spp',type=int,default=64)
    p.add_argument('--sampled-spp',type=int,help='different stochastic budget for a matched-time experiment')
    p.add_argument('--reference-spp',type=int,default=1024)
    p.add_argument('--resident',type=int,default=5)
    p.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    a=p.parse_args()
    if a.width<1 or a.spp<1 or (a.sampled_spp is not None and a.sampled_spp<1) or a.reference_spp<1 or a.resident<1 or not a.seeds or len(set(a.seeds))!=len(a.seeds): p.error('invalid arguments')
    exe=a.exe or ROOT/('build/rt_render.exe' if a.backend=='cpu' else 'build/rt_dxr.exe')
    a.out.mkdir(parents=True,exist_ok=True)
    write_map(a.out/'four.pfm',NORMALS,2,2)
    for i,n in enumerate(NORMALS): write_map(a.out/f'n{i}.pfm',[n],1,1)
    scene=(f'size {a.width} {a.width}\ncamera 0 0 4 0 0 0 0 1 0 36\n'
           'material base ggx .8 .8 .8 .3\nmaterial lamp light 5 5 5\n'
           'quad base -2 -2 0 4 0 0 0 4 0\n'
           'quad lamp .8 .25 2 .5 0 0 0 -.5 0\nenv .02 .02 .02\n'
           'uv-transform base .000000001 .000000001 .5 .5\n')
    scenes=[]
    for name in ['four']+[f'n{i}' for i in range(4)]:
        path=a.out/(name+'.rt')
        path.write_text(scene+f'normal-map {name}.pfm\n',encoding='ascii')
        scenes.append(path)
    # Constant maps are independently shaded; averaging their images estimates
    # the four point shading integral, not the material-prefilter result.
    reference=[]
    for seed in (7919,7927):
        group=[]
        for i in range(4):
            image,_,_=render(exe,scenes[i+1],a.out/f'ref-{seed}-{i}.pfm',
                             a.reference_spp,seed+100*i,a.backend,False,1)
            group.append(image)
        reference.append(sum(group)/4)
    ref=(reference[0]+reference[1])/2
    rows=[]
    for seed in a.seeds:
        modes=['filtered','sampled']; random.Random(seed).shuffle(modes)
        for order,mode in enumerate(modes):
            spp=(a.sampled_spp or a.spp) if mode=='sampled' else a.spp
            image,meta,wall=render(exe,scenes[0],a.out/f'{mode}-{seed}.pfm',spp,seed,
                                   a.backend,mode=='sampled',a.resident)
            diff=image-ref
            gpu_samples=meta.get('resident_ms',[])
            render_ms=(statistics.median(sample[0] for sample in gpu_samples) if gpu_samples
                       else meta['gpu_dispatch_ms']) if a.backend=='dxr' else meta['render_ms']
            rows.append({'seed':seed,'mode':mode,'spp':spp,'order':order,'mse':float(np.mean(diff*diff)),
                'signed_error':float(np.mean(diff)),
                'render_ms':render_ms,
                'gpu_initial_dispatch_ms':meta.get('gpu_dispatch_ms'),
                'gpu_resident_dispatch_ms':[sample[0] for sample in gpu_samples],
                'process_ms':wall,'gpu_as_build_ms':meta.get('gpu_as_build_ms'),
                'pso_ms':meta.get('pso_ms'),'adapter':meta.get('adapter')})
    result={'backend':a.backend,'width':a.width,'spp':a.spp,'sampled_spp':a.sampled_spp or a.spp,
            'reference_method':'mean of four separately shaded constant normals; two independent sets',
            'reference_spp_per_normal':a.reference_spp,'reference_seeds':[7919,7927],
            'reference_pair_mse':float(np.mean((reference[0]-reference[1])**2)),
            'normal_uv_scale':1e-9,'normal_uv_offset':[.5,.5],'rows':rows}
    (a.out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('reference_pair_mse',result['reference_pair_mse'])
    for mode in ('filtered','sampled'):
        data=[r for r in rows if r['mode']==mode]
        print(mode,'mse_median',statistics.median(r['mse'] for r in data),
              'mean_error_median',statistics.median(r['signed_error'] for r in data),
              'render_ms_median',statistics.median(r['render_ms'] for r in data),flush=True)


if __name__=='__main__': main()
