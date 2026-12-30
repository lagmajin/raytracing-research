"""Render the native Junkshop dial comparison. Optional OIDN is a separate post-pass."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
from PIL import Image
from studio_service import Studio
from studio_auto import read_pfm, display

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--api',choices=['dxr','vulkan'],default='vulkan')
    parser.add_argument('--oidn',type=Path,help='oidnDenoise executable with CUDA support')
    parser.add_argument('--quality',choices=['high','balanced','fast'],default='balanced')
    args=parser.parse_args()
    os.environ.update(RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
    for label in ('base','dial'):
        if label=='dial':
            os.environ['RT_STUDIO_JUNKSHOP']='1'
        else:
            os.environ.pop('RT_STUDIO_JUNKSHOP',None)
        target=args.folder/f'{args.api}-{label}.pfm'
        with Studio(args.api,args.scene,target,12) as studio:
            saved=studio.render()
            times=[studio.trace()['gpu_ms'] for _ in range(3)]
            print(json.dumps(dict(mode=label,ready=studio.ready,saved=saved,times=times,
                                  median=statistics.median(times))),flush=True)
        if args.oidn:
            result=target.with_suffix('.filtered.pfm')
            subprocess.run([args.oidn,'-d','cuda','--hdr',target,'-o',result,'-q',args.quality],check=True)
            target=result
        Image.fromarray(display(read_pfm(target))).save(target.with_suffix('.png'))

if __name__=='__main__':
    main()
