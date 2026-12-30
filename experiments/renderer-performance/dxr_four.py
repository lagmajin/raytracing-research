"""Agility 722. Compare each feature against the same scene and seed."""
import json, os, re, subprocess, sys
from pathlib import Path
import numpy as np
from mis_auto130 import read_pfm

out=Path('out/dxr-four')
out.mkdir(exist_ok=True,parents=True)
exe=Path('out/build722/Release/rt_dxr_agility.exe')
grid=out/'dynamic.rt'
lines=[l for l in Path('scenes/cornell.rt').read_text().splitlines() if not l.startswith('sphere')]
grid.write_text(('\n'.join(lines)+'\nsphere blue 0 1 0 0.0048828125\n').replace('size 64 64','size 512 512'))
rows=[]
for label,scene,params in [('dynamic',grid,['--sphere-grid','128','64','--move-spheres','0.00390625']),
                            ('kitchen',Path('out/interiors/kitchen/kitchen.rt'),[])]:
    modes={'clas':['--clustered'],'compressed':['--compressed1'],'move':['--move-clas'],'positions':['--object-positions']}
    if params:
        modes.update(write=['--ptlas'],translate=['--translate-partitions'])
    for block in range(int(sys.argv[1])):
        for name in (list(modes)[::-1] if block%2 else modes):
            image=out/f'{label}-{name}.pfm'
            cmd=[exe,scene,image,'2','42','4',*params,*modes[name]]
            proc=subprocess.run(cmd,capture_output=True,env=dict(os.environ,RT_STUDIO_TIMING='1'),timeout=120)
            image.with_suffix('.log').write_bytes(proc.stderr)
            if proc.returncode:
                raise RuntimeError((name,proc.returncode,proc.stderr[-300:]))
            data=json.loads(Path(str(image)+'.json').read_text())
            x=read_pfm(image)
            assert np.isfinite(x).all() and x.max()>0
            if not block and name=='clas':
                ref=x
            peak=max(map(int,re.findall(rb'studio_budget=\w+ local=(\d+)',proc.stderr)))
            row=dict(scene=label,mode=name,block=block,local_bytes=peak,rmse=float(np.sqrt(np.mean((ref-x)**2))),
                     changed=int(np.any(ref!=x,axis=2).sum()))
            for key in ['gpu_dispatch_ms','gpu_as_build_ms','gpu_update_ms','partition_bytes','update_bytes',
                        'packed_bytes','relocation_bytes','clas_alloc_bytes','cluster_blas_alloc_bytes','face_records']:
                row[key]=data[key]
            print(label,name,row['gpu_dispatch_ms'],row['rmse'],flush=True)
            rows.append(row)
            (out/'results.json').write_text(json.dumps(rows,indent=2))
