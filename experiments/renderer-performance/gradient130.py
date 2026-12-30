"""CN-02 derivative, offline replay. Equal total area-sample blocks, no GPU time claim."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, 'tools')
from pfm import read_pfm

records = [json.loads(s) for s in Path('docs/measurements/kitchen-paired-126.jsonl').read_text().splitlines()]
ref = read_pfm('out/vk-ref126-fixed.pfm')
seeds = [11, 23, 37]
blocks = []
for seed in seeds:
    path = Path(f'out/vk126-policy-{seed}.pfm')
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert all(r['sha256'] == digest for r in records if r['seed']==seed and r['mode']=='policy')
    blocks.append(read_pfm(path))

def mse(x):
    return float(np.mean((x-ref)**2))

for k, seed in enumerate(seeds):
    a, b, c = blocks[k], blocks[(k+1)%3], blocks[(k+2)%3]
    y = a @ [0.2126,0.7152,0.0722]
    baseline = (mse((a+b)/2)+mse((a+c)/2))/2
    for mode, v in [('linear',y),('log',np.log1p(np.maximum(y,0)))]:
        padded = np.pad(v,1,mode='edge')
        g = sum(abs(v-u) for u in (padded[1:-1,:-2],padded[1:-1,2:],
                                    padded[:-2,1:-1],padded[2:,1:-1]))/4
        # Give the upper half two extra blocks each, the rest none.
        idx = np.argsort(g.ravel(),kind='stable')[g.size//2:]
        assert len(idx)*2 == g.size
        candidate = a.copy()
        candidate.reshape(-1,3)[idx] = ((a+b+c)/3).reshape(-1,3)[idx]
        assert np.array_equal(candidate.reshape(-1,3)[idx], ((a+b+c)/3).reshape(-1,3)[idx])
        print(json.dumps(dict(seed=seed,mode=mode,uniform=baseline,adaptive=mse(candidate))))
