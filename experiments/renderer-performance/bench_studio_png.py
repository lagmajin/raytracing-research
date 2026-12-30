"""Compare resident Studio PNG requests with archived Blender Filmic frames."""
import argparse
import json
import os
from pathlib import Path
import time

import cv2
import numpy as np

from studio_png import StudioPNG


def run(args, api, spp):
    name=f'{api}-{spp}'
    out=args.output/(name+'.png')
    t=time.perf_counter()
    with StudioPNG(api,args.scene,spp,1920,1080,args.dll,args.lut,
                   direct=args.direct,parallel=args.parallel,albedo=args.albedo) as session:
        startup=(time.perf_counter()-t)*1000
        cold=session.submit(out).result()
        runs=[session.submit(out).result() for _ in range(3)]
        start=time.perf_counter()
        paths=[args.output/f'{name}-{i}.png' for i in range(4)]
        jobs=[session.submit(p) for p in paths]
        batch=[job.result() for job in jobs]
        interval=(time.perf_counter()-start)*250
    image=cv2.imread(str(out))
    assert image.shape==(1080,1920,3)
    for p in paths:
        assert np.array_equal(cv2.imread(str(p)),image)
        p.unlink()
    ref=cv2.imread(str(args.reference/f'{name}-oidn-ev-1.png'))
    diff=abs(image.astype(np.float32)-ref)
    stats=dict(startup_ms=startup,cold=cold,runs=runs,batch=batch,interval_ms=interval,
               mae=float(diff.mean()),peak=float(diff.max()),p99=float(np.percentile(diff,99)),
               rmse=float(np.sqrt((diff*diff).mean())))
    (args.output/(name+'.json')).write_text(json.dumps(stats,indent=2)+'\n')
    print(name, np.median([r['end_ms'] for r in runs]),interval,stats['mae'],stats['peak'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for arg in ('scene','dll','lut','reference','output'):
        parser.add_argument(arg,type=Path)
    parser.add_argument('--direct',action='store_true')
    parser.add_argument('--parallel',action='store_true')
    parser.add_argument('--albedo',action='store_true')
    args=parser.parse_args()
    args.output.mkdir(exist_ok=True,parents=True)
    for k in list(os.environ):
        if k.startswith('RT_STUDIO_'): del os.environ[k]
    os.environ.update(RT_STUDIO_GLASS='1',RT_STUDIO_NORMAL='1',RT_STUDIO_NTC='quality')
    for spp in (12,48):
        for api in ('dxr','vulkan'):
            run(args,api,spp)
