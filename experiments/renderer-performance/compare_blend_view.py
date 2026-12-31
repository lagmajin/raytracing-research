"""Develop matched linear renders using the source .blend, without fitting exposure."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import OpenEXR
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'tools'))
from blender_display import develop
from pfm import read_pfm


def compare(a,b):
    if a.shape!=b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError('Expected matching finite RGB images')
    diff=np.abs(a.astype(np.float64)-b)
    return dict(mae=float(diff.mean()),rmse=float(np.sqrt(np.mean(diff**2))),
                p99=float(np.percentile(diff,99)))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('blend',type=Path)
    p.add_argument('folder',type=Path)
    args=p.parse_args()
    root=args.folder
    with OpenEXR.File(str(root/'cycles.exr')) as f:
        ref=f.channels()['RGB'].pixels.copy()
    h,w,_=ref.shape
    with (root/'cycles.pfm').open('wb') as f:
        f.write(f'PF\n{w} {h}\n-1.0\n'.encode())
        ref[::-1].astype('<f4').tofile(f)
    results={}
    for api in ('cycles','dxr','vulkan'):
        film=root/(api+'.pfm')
        rgb=read_pfm(film,dtype=np.float32)
        if api!='cycles':
            OpenEXR.File({'compression':OpenEXR.ZIP_COMPRESSION},{'RGB':rgb}).write(str(root/(api+'.exr')))
        png=root/(api+'.png')
        develop(args.blend,film,png)
        with Image.open(png) as im:
            display=np.array(im.convert('RGB'))
        if api=='cycles':target=display
        results[api]=dict(linear=compare(rgb,ref),display8=compare(display,target),
                          linear_mean=rgb.mean((0,1),dtype=np.float64).tolist(),
                          display_mean=display.mean((0,1)).tolist())
    (root/'comparison.json').write_text(json.dumps(results,indent=2)+'\n')
    print(json.dumps(results))


if __name__=='__main__':
    main()
