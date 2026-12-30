"""Kitchen release A/B. Run with Agility 1.722.1-preview and preview DXC."""
import argparse
from pathlib import Path
import time
import json
import subprocess
import numpy as np
from mis_auto130 import read_pfm
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('exe',type=Path)
parser.add_argument('out',type=Path)
args=parser.parse_args()
args.out.mkdir(exist_ok=False)
modes={'classic':[], 'clas':['--clustered'], 'gpu':['--gpu-cluster-args'], 'templates':['--cluster-templates']}
rows=[]
for block in range(6):
    order=list(modes)
    if block%2:
        order.reverse()
    for name in order:
        dst=args.out/(name+'.pfm')
        start=time.perf_counter()
        subprocess.run([args.exe,'out/interiors/kitchen/kitchen.rt',dst,'2','42','4',*modes[name]],check=True)
        elapsed=time.perf_counter()-start
        stats=json.loads(dst.with_suffix('.pfm.json').read_text())
        image=read_pfm(dst).astype(float)
        if not rows:
            ref=image
        if image.shape!=(1080,1920,3) or not np.isfinite(image).all():
            raise ValueError('bad image')
        if name=='gpu' and not stats['gpu_cluster_args']: raise RuntimeError('missing GPU build')
        if name=='templates' and not stats['cluster_templates']: raise RuntimeError('missing template build')
        err=image-ref
        row=dict(block=block,mode=name,seconds=elapsed,mse=np.mean(err**2),peak=abs(err).max(),
                 changed=int(np.any(err!=0,axis=2).sum()))
        for key in ('gpu_as_build_ms','gpu_dispatch_ms','cluster_count','clas_alloc_bytes','cluster_blas_alloc_bytes'):
            row[key]=stats[key]
        rows.append(row)
        (args.out/'results.json').write_text(json.dumps(rows,indent=2))
