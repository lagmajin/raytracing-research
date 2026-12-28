"""Compare an auto-specialized pipeline and roomdense with identical resident resources."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import numpy as np
from resident_room import check
from room_shutter import native

rows=[]
with TemporaryDirectory() as tmp:
    for room in ('bathroom','kitchen'):
        for mode in ('roomhq','quality32'):
            settings=dict(repeats=12,ray_only=True)
            ref,_=native(room,'vulkan',mode,**settings,batches=11,variant='roomdense',capture=Path(tmp)/'ref.npy')
            check(ref)
            row,_=native(room,'vulkan',mode,**settings,batches=21,variant='roomauto',paired=True,probe_deep=True,
                         capture=Path(tmp)/'auto.npy')
            if any(row[k]!=ref[k] for k in ('vertex_bytes','triangle_bytes','gbuffer_bytes')):
                raise ValueError('memory layout changed')
            delta=np.load(Path(tmp)/'auto.npy')-np.load(Path(tmp)/'ref.npy')
            if not np.isfinite(delta).all():
                raise ValueError('nonfinite pixels')
            row.update(reference_sha256=ref['sha256'],changed_pixels=int(np.any(delta!=0,axis=2).sum()),
                       max_abs=float(np.abs(delta).max()),mse=float(np.mean(np.square(delta,dtype=np.float64))))
            del delta
            a,b=row['reference_ms'][2:],row['batch_ms'][2:-1]
            if len(a)!=18 or len(b)!=18 or min(a+b)<=0:
                raise ValueError('invalid timings')
            gains=[100*(1-y/x) for x,y in zip(a,b)]
            print(room,mode,round(median(a),3),round(median(b),3),round(median(gains),2),
                  sum(g>0 for g in gains),row['changed_pixels'],row['max_abs'],row['mse'],flush=True)
            rows.append(row)
Path('docs/measurements/auto-room.json').write_text(json.dumps(rows,indent=2)+'\n')
