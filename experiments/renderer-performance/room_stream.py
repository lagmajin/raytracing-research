"""Compare single submission and per-output fence with unchanged native samples."""
import json
from pathlib import Path
from statistics import median
from room_shutter import native

rows=[]
for room in ('kitchen','bathroom'):
    for spp in (2,1):
        digest=None
        for stream in (False,True,True,False):
            r,_=native(room,'vulkan','roomhq',repeats=spp,ray_only=True,batches=64,
                       variant='roomauto',native_hd=True,film_pair=spp==2,stream=stream)
            digest=digest or r['sha256']
            t=r['batch_ms'][4:]
            if len(t)!=60 or min(t)<=0 or r['sha256']!=digest:
                raise ValueError('invalid timings or different image')
            r.update(spp=spp,stream=stream)
            print(room,spp,stream,median(t),sorted(t)[56],sum(v<=5 for v in t),flush=True)
            rows.append(r)
        Path('docs/measurements/room-stream.json').write_text(json.dumps(rows,indent=2)+'\n')
