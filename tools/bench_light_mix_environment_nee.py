"""Compare CPU or DXR Light Mix HDR sampling using an existing reference."""
import argparse
import json
import math
from pathlib import Path
import random
import statistics
import subprocess
import time

import numpy as np
from pfm import read_pfm


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe',type=Path,help='renderer executable; defaults to CPU or DXR according to --dxr')
    parser.add_argument('--dxr',action='store_true',help='run DXR Light Mix and record GPU dispatch timing')
    parser.add_argument('--scene',type=Path,default=Path('out/environment-nee/scene.rt'))
    parser.add_argument('--reference',type=Path,default=Path('out/environment-nee/reference.pfm'))
    parser.add_argument('--out',type=Path,default=Path('out/light-mix-environment-nee'))
    parser.add_argument('--spp',type=int,default=16)
    parser.add_argument('--depth',type=int,default=4)
    parser.add_argument('--seeds',nargs='+',type=int,default=[1709,1877,2027,2357,2593])
    args=parser.parse_args()
    if args.spp<1 or args.depth<1 or not args.seeds or len(set(args.seeds))!=len(args.seeds):
        parser.error('spp, depth and unique seeds are required')
    exe=(args.exe or Path('build/rt_dxr.exe' if args.dxr else 'build/rt_light_mix.exe')).resolve()
    scene=args.scene.resolve(); reference=read_pfm(args.reference)
    args.out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for seed in args.seeds:
        modes=[False,True]
        random.Random(seed).shuffle(modes)
        for enabled in modes:
            folder=args.out/(f'{seed}-'+('env-nee' if enabled else 'baseline'))
            command=[str(exe),str(scene),str(folder),str(args.spp),str(seed),str(args.depth)]
            if args.dxr: command.append('--light-mix')
            if enabled: command.append('--env-nee')
            start=time.perf_counter()
            result=subprocess.run(command,capture_output=True,text=True)
            elapsed=(time.perf_counter()-start)*1000
            if result.returncode: raise RuntimeError(result.stderr)
            image=read_pfm(folder/'beauty.pfm')
            if image.shape!=reference.shape: raise ValueError('reference dimensions differ')
            row={'seed':seed,'env_nee':enabled,'process_ms':elapsed,
                 'mse':float(np.mean((image-reference)**2))}
            if args.dxr:
                metadata=json.loads((folder/'render.json').read_text(encoding='utf-8'))
                gpu_ms=metadata.get('gpu_dispatch_ms')
                if isinstance(gpu_ms,bool) or not isinstance(gpu_ms,(int,float)) or not math.isfinite(gpu_ms) or gpu_ms<0:
                    raise ValueError('invalid GPU dispatch time')
                if metadata.get('environment_nee') is not enabled or not metadata.get('light_mix'):
                    raise ValueError('DXR render metadata does not match the requested mode')
                row.update(gpu_dispatch_ms=gpu_ms,adapter=metadata.get('adapter'),
                           environment_cdf_bytes=metadata.get('environment_cdf_bytes'))
            rows.append(row)
    result={'backend':'dxr' if args.dxr else 'cpu',
            'scene':str(scene),'reference':str(args.reference.resolve()),
            'spp':args.spp,'depth':args.depth,'rows':rows}
    (args.out/'report.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    for enabled in (False,True):
        group=[row for row in rows if row['env_nee']==enabled]
        print('env_nee=',enabled,'median process_ms=',statistics.median(r['process_ms'] for r in group),
              'median mse=',statistics.median(r['mse'] for r in group))
        if args.dxr:
            print('median gpu_dispatch_ms=',statistics.median(r['gpu_dispatch_ms'] for r in group))


if __name__=='__main__':
    main()
