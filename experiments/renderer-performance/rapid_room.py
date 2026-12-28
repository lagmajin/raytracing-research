"""Single-frame GPU latency in milliseconds, including tails, on the two resident scenes."""
import json
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import numpy as np
from room_shutter import native

trim=sys.argv[1:]==['--trim']
if sys.argv[1:] and not trim:
    raise SystemExit('usage: rapid_room.py [--trim]')
variants=('roomrapid','roomtrim') if trim else ('roomauto','roomrapid')
cases=[('kitchen',4)] if trim else [('kitchen',4),('bathroom',4),('kitchen',1),('bathroom',1)]
rows=[]
with TemporaryDirectory() as tmp:
    for room,spp in cases:
        for variant in variants:
            r,_=native(room,'vulkan','roomhq',repeats=1,ray_only=True,batches=65,
                       variant=variant,native_hd=spp==1,paired=variant==variants[1],capture=Path(tmp)/(variant+'.npy'))
            if variant==variants[0]:
                ref=r
                continue
            d=np.load(Path(tmp)/(variants[0]+'.npy'))-np.load(Path(tmp)/(variants[1]+'.npy'))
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
Path('docs/measurements/trim-room.json' if trim else 'docs/measurements/rapid-room.json').write_text(json.dumps(rows,indent=2)+'\n')
