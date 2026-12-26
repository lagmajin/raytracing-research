"""Compare OIDN color-only and same-sample guides against two CPU references."""
import argparse
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

import numpy as np

from pfm import read_pfm

ROOT=Path(__file__).resolve().parents[1]


def invoke(command):
    start=time.perf_counter()
    result=subprocess.run([str(x) for x in command],capture_output=True,text=True)
    elapsed=(time.perf_counter()-start)*1000
    if result.returncode: raise ValueError(f'{command}: {result.stderr}')
    return elapsed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpu',type=Path,required=True)
    parser.add_argument('--dxr',type=Path,required=True)
    parser.add_argument('--probe',type=Path,required=True)
    parser.add_argument('--oidn-bin',type=Path,required=True)
    parser.add_argument('--scene',type=Path,default=ROOT/'scenes/cornell.rt')
    parser.add_argument('--spp',type=int,default=16)
    parser.add_argument('--reference-spp',type=int,default=1024)
    parser.add_argument('--depth',type=int,default=5)
    parser.add_argument('--seeds',type=int,nargs='+',default=[1709,1877,2027])
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.spp<1 or args.reference_spp<1 or args.depth<1 or not args.seeds or len(set(args.seeds))!=len(args.seeds) or any(seed in (7937,7949) for seed in args.seeds):
        parser.error('spp, depth, and unique seeds are required')
    if args.output.exists(): parser.error('output exists')
    cpu,dxr,probe,runtime,scene=(p.resolve(strict=True) for p in (args.cpu,args.dxr,args.probe,args.oidn_bin,args.scene))
    rows=[]
    with tempfile.TemporaryDirectory(prefix='rt-oidn-eval-') as folder:
        folder=Path(folder); refs=[]
        for i,seed in enumerate((7937,7949)):
            path=folder/f'reference{i}.pfm'
            invoke([cpu,scene,path,args.reference_spp,seed,args.depth,'--workers','4','--camera-iid'])
            refs.append(read_pfm(path))
        def mse(image): return float(np.mean((image-refs[0])*(image-refs[1])))
        for backend,exe in (('cpu',cpu),('dxr',dxr)):
            for seed in args.seeds:
                prefix=folder/f'{backend}-{seed}'
                beauty=Path(str(prefix)+'.pfm')
                emission=Path(str(prefix)+'-emission.raw')
                render_ms=invoke([exe,scene,beauty,args.spp,seed,args.depth,'--camera-iid','--denoise-aov',prefix,
                                  '--emission-aov',emission])
                raw=read_pfm(beauty)
                row={'backend':backend,'seed':seed,'render_process_ms':render_ms,'raw_corrected_mse':mse(raw)}
                modes=[('color',[]),('guides',['--guides',prefix]),
                       ('emission',['--emission-raw',emission]),
                       ('emission_guides',['--emission-raw',emission,'--guides',prefix])]
                for name,flags in modes:
                    output=Path(str(prefix)+f'-{name}.pfm')
                    elapsed=invoke([sys.executable,ROOT/'tools/denoise_oidn.py',beauty,output,
                                    '--probe',probe,'--oidn-bin',runtime,'--threads','4',*flags])
                    row[name+'_process_ms']=elapsed
                    row[name+'_corrected_mse']=mse(read_pfm(output))
                rows.append(row)
    report={'scene':scene.name,'reference':'two independent CPU renders, seeds 7937 and 7949',
            'reference_spp_each':args.reference_spp,'spp':args.spp,'depth':args.depth,
            'seeds':args.seeds,'oidn':'CPU RT filter, 4 threads, cleanAux=false',
            'metric':'mean((image-referenceA)*(image-referenceB)); references are finite',
            'rows':rows}
    with args.output.open('x',encoding='utf-8') as stream: json.dump(report,stream,indent=2,allow_nan=False); stream.write('\n')
    for backend in ('cpu','dxr'):
        group=[r for r in rows if r['backend']==backend]
        print(backend,*(f'{key}={statistics.median(r[key] for r in group):.6g}'
                        for key in ('raw_corrected_mse','color_corrected_mse','guides_corrected_mse',
                                    'emission_corrected_mse','emission_guides_corrected_mse')))


if __name__=='__main__':
    try: main()
    except (OSError,ValueError,KeyError) as exc: raise SystemExit(f'bench_denoise_guides: {exc}')
