"""Measure linear RGB error against an independently rendered PFM reference."""
import json
import sys
from pathlib import Path
import numpy as np


def read_pfm(path):
    with path.open('rb') as f:
        if f.readline().strip() != b'PF':
            raise ValueError('expected RGB PFM')
        w, h = map(int, f.readline().split())
        if float(f.readline()) >= 0:
            raise ValueError('expected little-endian PFM')
        a = np.fromfile(f, dtype='<f4')
    if a.size != w * h * 3 or not np.isfinite(a).all():
        raise ValueError('invalid image')
    return a.reshape(h, w, 3).astype(np.float64)


reference = read_pfm(Path(sys.argv[1]))
for filename in sys.argv[2:]:
    path = Path(filename)
    candidate = read_pfm(path)
    if candidate.shape != reference.shape:
        raise ValueError('image dimensions differ')
    delta = candidate - reference
    metadata = json.loads(path.with_suffix('.pfm.json').read_text())
    samples = [item[0] for item in metadata['resident_ms'][2:]]
    if not samples:
        raise ValueError('missing resident timestamps')
    print(json.dumps(dict(image=path.name, mse=float(np.mean(delta**2)),
                          bias=float(np.mean(delta)), maximum=float(np.max(np.abs(delta))),
                          dispatch_ms=samples)))
