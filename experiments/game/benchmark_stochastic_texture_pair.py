"""Compare shared stochastic albedo/normal texel selection to paired references."""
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

COLORS=[(.08,.25,.75),(.85,.12,.07),(.1,.75,.18),(.9,.72,.08)]
NORMALS=[(.2,.5,.9),(.8,.5,.9),(.5,.2,.9),(.5,.8,.9)]


def write_map(path,values,w,h):
    pixels=[c for value in values for c in value]
    path.write_bytes(f'PF\n{w} {h}\n-1.0\n'.encode('ascii')+
                     struct.pack('<'+str(len(pixels))+'f',*pixels))


def render(exe,scene,out,spp,seed,backend,combined,resident):
    flags=['--camera-iid']
    if backend=='dxr': flags+=['--no-stats','--static-no-stats','--resident',str(resident)]
    else: flags+=['--workers','1']
    if combined: flags+=['--stochastic-albedo','--stochastic-normal']
    start=time.perf_counter()
    subprocess.run([str(exe),str(scene),str(out),str(spp),str(seed),'2',*flags],
                   check=True,capture_output=True)
    wall=(time.perf_counter()-start)*1000
    meta=json.loads(Path(str(out)+'.json').read_text())
    gpu=meta.get('resident_ms',[])
    render_ms=(statistics.median(x[0] for x in gpu) if gpu else meta['gpu_dispatch_ms']) if backend=='dxr' else meta['render_ms']
    return read_pfm(out).astype(np.float64),meta,render_ms,wall


def paired_ratio(rows,key):
    filtered={r['seed']:r[key] for r in rows if r['mode']=='filtered'}
    shared={r['seed']:r[key] for r in rows if r['mode']=='shared'}
    ratios=[shared[s]/filtered[s] for s in sorted(filtered)]
    rng=random.Random(90210)
    boot=[]
    for _ in range(50000):
        boot.append(statistics.mean(rng.choice(ratios) for _ in ratios))
    boot.sort()
    return {'shared_over_filtered_mean':statistics.mean(ratios),
            'shared_over_filtered_median':statistics.median(ratios),
            'bootstrap_mean_95':[boot[1250],boot[48749]],
            'paired_ratios':ratios}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--backend',choices=('cpu','dxr'),default='cpu')
    p.add_argument('--exe',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--width',type=int,default=32)
    p.add_argument('--spp',type=int,default=64)
    p.add_argument('--reference-spp',type=int,default=1024)
    p.add_argument('--shared-spp',type=int,
                   help='SPP for shared mode; defaults to --spp')
    p.add_argument('--resident',type=int,default=5)
    p.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027,2357,2593])
    a=p.parse_args()
    if a.width<1 or a.spp<1 or (a.shared_spp is not None and a.shared_spp<1) or a.reference_spp<1 or a.resident<1 or not a.seeds or len(set(a.seeds))!=len(a.seeds):
        p.error('invalid arguments')
    if a.shared_spp is None:
        a.shared_spp=a.spp
    if a.out is None:
        a.out=ROOT/f'out/game/stochastic-texture-pair-{a.backend}'
    exe=a.exe or ROOT/('build/rt_render.exe' if a.backend=='cpu' else 'build/rt_dxr.exe')
    a.out.mkdir(parents=True,exist_ok=True)
    write_map(a.out/'colors.pfm',COLORS,2,2)
    write_map(a.out/'normals.pfm',NORMALS,2,2)
    for i,(color,normal) in enumerate(zip(COLORS,NORMALS)):
        write_map(a.out/f'color{i}.pfm',[color],1,1)
        write_map(a.out/f'normal{i}.pfm',[normal],1,1)
    common=(f'size {a.width} {a.width}\ncamera 0 0 4 0 0 0 0 1 0 36\n'
            'material base ggx .8 .8 .8 .3\nmaterial lamp light 5 5 5\n'
            'quad base -2 -2 0 4 0 0 0 4 0\n'
            'quad lamp .8 .25 2 .5 0 0 0 -.5 0\nenv .02 .02 .02\n'
            'uv-transform base .000000001 .000000001 .5 .5\n')
    paired=[]
    for i in range(4):
        scene=a.out/f'paired{i}.rt'
        scene.write_text(common+f'albedo-map base color{i}.pfm\nnormal-map normal{i}.pfm\n',encoding='ascii')
        paired.append(scene)
    textured=a.out/'textured-pair.rt'
    textured.write_text(common+'albedo-map base colors.pfm\nnormal-map normals.pfm\n',encoding='ascii')
    refs=[]
    for seed in (7919,7927):
        images=[]
        for i,scene in enumerate(paired):
            image,_,_,_=render(exe,scene,a.out/f'ref-{seed}-{i}.pfm',a.reference_spp,
                               seed+101*i,a.backend,False,1)
            images.append(image)
        refs.append(sum(images)/len(images))
    target=(refs[0]+refs[1])/2
    rows=[]
    for seed in a.seeds:
        # Alternate which mode runs first while preserving the same seed pair.
        modes=('filtered','shared') if len(rows)//2%2==0 else ('shared','filtered')
        for order,mode in enumerate(modes):
            mode_spp=a.shared_spp if mode=='shared' else a.spp
            image,meta,render_ms,wall=render(exe,textured,a.out/f'{mode}-{seed}.pfm',mode_spp,
                                             seed,a.backend,mode=='shared',a.resident)
            diff=image-target
            rows.append({'seed':seed,'mode':mode,'order':order,'spp':mode_spp,
                         'mse':float(np.mean(diff*diff)),'signed_error':float(np.mean(diff)),
                         'render_ms':render_ms,'process_ms':wall,
                         'resident_ms':[x[0] for x in meta.get('resident_ms',[])],
                         'stochastic_albedo':meta.get('stochastic_albedo'),
                         'stochastic_normal':meta.get('stochastic_normal'),
                         'adapter':meta.get('adapter')})
    result={'backend':a.backend,'width':a.width,'spp':a.spp,'shared_spp':a.shared_spp,
            'reference_method':'mean of four paired constant albedo/normal texel combinations; two independent groups',
            'reference_spp_per_pair':a.reference_spp,'reference_seeds':[7919,7927],
            'reference_pair_mse':float(np.mean((refs[0]-refs[1])**2)),
            'paired_ratio':{'mse':paired_ratio(rows,'mse'),
                            'render_ms':paired_ratio(rows,'render_ms')},
            'rows':rows}
    (a.out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('reference_pair_mse',result['reference_pair_mse'])
    for mode in ('filtered','shared'):
        data=[r for r in rows if r['mode']==mode]
        print(mode,'mse_median',statistics.median(r['mse'] for r in data),
              'mean_error_median',statistics.median(r['signed_error'] for r in data),
              'render_ms_median',statistics.median(r['render_ms'] for r in data),flush=True)
    for metric,stats in result['paired_ratio'].items():
        print(metric,'shared/filtered mean ratio',stats['shared_over_filtered_mean'],
              'bootstrap_95',stats['bootstrap_mean_95'],flush=True)


if __name__=='__main__': main()
