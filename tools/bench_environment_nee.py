"""Compare CPU environment sampling against a high-spp reference on a synthetic sky."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess
import time

import numpy as np
from pfm import read_pfm


def render(exe, scene, output, spp, seed, env_nee):
    args=[str(exe),str(scene),str(output),str(spp),str(seed),'4','--camera-strata','--workers','1']
    if env_nee: args.append('--env-nee')
    start=time.perf_counter()
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
    process_ms=(time.perf_counter()-start)*1000
    metadata=json.loads(Path(str(output)+'.json').read_text())
    return read_pfm(output),metadata,process_ms


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',type=Path,default=Path('build/rt_render.exe'))
    parser.add_argument('--out',type=Path,default=Path('out/environment-nee'))
    parser.add_argument('--width',type=int,default=48)
    parser.add_argument('--reference-spp',type=int,default=2048)
    parser.add_argument('--baseline-spp',type=int,default=32)
    parser.add_argument('--env-spp',type=int,default=16)
    parser.add_argument('--sky',choices=('spot','uniform'),default='spot')
    parser.add_argument('--seeds',nargs='+',type=int,default=[1709,1877,2027,2357,2593])
    args=parser.parse_args()
    if args.width<1 or min(args.reference_spp,args.baseline_spp,args.env_spp)<1 or not args.seeds or len(set(args.seeds))!=len(args.seeds):
        parser.error('sizes, sample counts, and unique seeds must be positive')
    args.out.mkdir(parents=True,exist_ok=True)
    sky=np.full((32,64,3),.01 if args.sky=='spot' else 1.,dtype=np.float32)
    if args.sky=='spot': sky[15:17,48:50,:]=np.array([150.,120.,80.],dtype=np.float32)
    with (args.out/'sky.pfm').open('wb') as f:
        f.write(b'PF\n64 32\n-1.0\n')
        f.write(np.ascontiguousarray(sky[::-1],dtype='<f4').tobytes())
    scene=args.out/'scene.rt'
    scene.write_text(f'''size {args.width} {args.width}
camera 0 0 4 0 0 0 0 1 0 36
material plane diffuse .8 .8 .8
material blocker diffuse .3 .3 .3
quad plane -2 -2 0 4 0 0 0 4 0
sphere blocker .45 .2 .7 .25
envmap sky.pfm
''',encoding='ascii')
    reference,ref_meta,ref_process=render(args.exe,scene,args.out/'reference.pfm',args.reference_spp,7919,True)
    rows=[]
    for seed in args.seeds:
        modes=['baseline','env_nee']
        random.Random(seed).shuffle(modes)
        for mode in modes:
            image,meta,process_ms=render(args.exe,scene,args.out/(mode+'.pfm'),
                                         args.baseline_spp if mode=='baseline' else args.env_spp,seed,mode=='env_nee')
            delta=image-reference
            rows.append({'seed':seed,'mode':mode,'render_ms':meta['render_ms'],'process_ms':process_ms,
                         'cdf_setup_ms':meta['environment_distribution_ms'],
                         'cdf_bytes':meta['environment_distribution_bytes'],
                         'primary_rays':meta['primary_rays'],'bounce_rays':meta['bounce_rays'],
                         'shadow_rays':meta['shadow_rays'],'mse':float(np.mean(delta*delta))})
    results={'scene':f'synthetic 64x32 linear RGB {args.sky} sky, plane and blocker',
             'width':args.width,'reference_spp':args.reference_spp,'reference_seed':7919,
             'reference_method':'env_nee','reference_render_ms':ref_meta['render_ms'],
             'reference_process_ms':ref_process,'baseline_spp':args.baseline_spp,'env_spp':args.env_spp,
             'rows':rows}
    (args.out/'report.json').write_text(json.dumps(results,indent=2)+'\n',encoding='utf-8')
    for mode in ('baseline','env_nee'):
        group=[r for r in rows if r['mode']==mode]
        print(mode,'median render ms',statistics.median(r['render_ms'] for r in group),
              'median MSE',statistics.median(r['mse'] for r in group),
              'median shadow rays',statistics.median(r['shadow_rays'] for r in group),flush=True)


if __name__=='__main__': main()
