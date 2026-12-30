"""Summarize fresh-process logs and rescore last images against authored.py references."""
import hashlib
import json
from pathlib import Path
from statistics import median
import sys

import mitsuba as mi
import numpy as np

mi.set_variant('scalar_rgb')
folder=Path(sys.argv[1])
source=Path('out/authored')


def pixels(path):
    bitmap=mi.Bitmap(str(path)).convert(mi.Bitmap.PixelFormat.RGB,mi.Struct.Type.Float32,False)
    array=np.array(bitmap)
    if array.shape!=(1080,1920,3) or not np.isfinite(array).all():
        raise ValueError(path)
    return array


report={}
for name in ('kitchen','classroom','junkshop'):
    rows=json.loads((folder/f'{name}.json').read_text())
    refs=json.loads((folder/f'{name}-references.json').read_text())
    last=len(rows['fast'])-1
    assert last>=0 and all(len(r)==last+1 for r in (*rows.values(),*refs.values()))
    paths={'native':folder/name/f'{name}-native.exr','port':source/f'{name}-port.exr'}
    paths.update({k:folder/f'{name}-{k}-{last}'/f'{name}-custom.pfm' for k in rows})
    reference=pixels(source/f'{name}-ref.exr')
    errors={k:float(np.sqrt(np.mean((pixels(p).astype(float)-reference)**2))) for k,p in paths.items()}
    for field in ('sha256','rgb_sha256'):
        if len({r.get(field) for v in rows.values() for r in v})!=1:
            raise ValueError(f'{name}: mismatch in {field}')
    if errors['base']!=errors['fast']:
        raise ValueError('RMSE changed')
    print(name)
    for k,v in rows.items():
        print(k,{key:round(median(r[key] for r in v),2) for key in v[0] if key.endswith('_ms')})
    print({k:median(v) for k,v in refs.items()}, errors)
    report[name]=dict(trials=rows,reference_process_ms=refs,rmse=errors,
                      reference_sha256=hashlib.sha256((source/f'{name}-ref.exr').read_bytes()).hexdigest())
(folder/'startup-results.json').write_text(json.dumps(report,indent=2)+'\n')
