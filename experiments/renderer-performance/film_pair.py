"""Native full HD 2 spp workload with one output and two independent ray samples."""
import json
from pathlib import Path
from statistics import median
from room_shutter import native

rows=[]
for room in ('kitchen','bathroom'):
    r,_=native(room,'vulkan','roomhq',repeats=2,ray_only=True,batches=64,
               variant='roomauto',native_hd=True,film_pair=True)
    t=r['batch_ms'][4:]
    if len(t)!=60 or min(t)<=0 or r['gbuffer_bytes']!=1024:
        raise ValueError('invalid timing or attachment allocation')
    print(room,median(t),sorted(t)[56],sum(v<=5 for v in t),flush=True)
    rows.append(r)
Path('docs/measurements/film-pair.json').write_text(json.dumps(rows,indent=2)+'\n')
