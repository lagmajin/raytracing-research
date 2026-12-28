"""Single-frame GPU latency in milliseconds, including tails, on the two resident scenes."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import numpy as np
from room_shutter import native

rows=[]
with TemporaryDirectory() as tmp:
    for room,spp in [('kitchen',4),('bathroom',4),('kitchen',1),('bathroom',1)]:
        for variant in ('roomauto','roomrapid'):
            r,_=native(room,'vulkan','roomhq',repeats=1,ray_only=True,batches=65,
                       variant=variant,native_hd=spp==1,paired=variant=='roomrapid',capture=Path(tmp)/(variant+'.npy'))
            if variant=='roomauto':
                ref=r
                continue
            d=np.load(Path(tmp)/'roomauto.npy')-np.load(Path(tmp)/'roomrapid.npy')
            if not np.isfinite(d).all() or r['gbuffer_bytes']!=1024:
                raise ValueError('invalid rendering')
            a,b=r['reference_ms'][4:],r['batch_ms'][4:-1]
            r.update(spp=spp,reference_sha256=ref['sha256'],max_abs=float(np.abs(d).max()),
                     mse=float(np.mean(np.square(d,dtype=np.float64))))
            for values in (a,b):
                if len(values)!=60 or min(values)<=0:
                    raise ValueError('missing timings')
                print(room,spp,median(values),sorted(values)[56],sum(v<=5 for v in values),flush=True)
            print(r['mse'],r['max_abs'],flush=True)
            rows.append(r)
Path('docs/measurements/rapid-room.json').write_text(json.dumps(rows,indent=2)+'\n')
