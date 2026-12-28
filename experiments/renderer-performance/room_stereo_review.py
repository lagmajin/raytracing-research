"""Aggregate all measured pairs, including slow batches. Run from the repo root."""
import json
from pathlib import Path

import numpy as np


def summarize(name):
    path=Path(f'docs/measurements/room-stereo-{name}.json')
    for room, runs in json.loads(path.read_text()).items():
        for r in runs:
            assert r['full_sha256']==r['reuse_sha256']
            assert len(r['full_ms'])==len(r['reuse_ms'])>0
            if r['reference_first'] is not None:
                assert len(r['reference_first'])==len(r['full_ms'])
        a,b=(np.concatenate([r[k] for r in runs]) for k in ('full_ms','reuse_ms'))
        assert np.all(np.isfinite(a+b)) and np.all(a>0) and np.all(b>0)
        print(f'| [{name}](measurements/{path.name}) | {room} | {np.median(a):.3f} | '
              f'{np.median(b):.3f} | {100*(1-np.median(b/a)):+.1f}% | '
              f'{1000/np.median(b):.1f} | {np.percentile(b,95):.3f} | '
              f'{sum(b<=5)}/{len(b)} |')


if __name__=='__main__':
    for name in ('dxr','vulkan','mask','dxr-sweep','mask-sweep'):
        summarize(name)
