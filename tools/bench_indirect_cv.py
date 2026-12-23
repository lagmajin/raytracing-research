"""First diffuse direction control variate, independent pilot and evaluation."""
import json
import random
import subprocess
from pathlib import Path
from time import perf_counter

import numpy as np
from reference import read_pfm

a, b = [read_pfm(Path("out/direct_budget_refs")/f"cornell_{s}.pfm").reshape(-1, 3).astype(float)
        for s in ("ref", "ref2")]
path = Path("out/cv.bin")
tile = np.arange(4096)//512*8 + (np.arange(4096)%64)//8


def trace(seed, spp, probe):
    ms = float(subprocess.check_output(["build/rt_indirect_cv", str(spp), str(seed), str(probe), path]))
    data = np.fromfile(path, dtype=np.float64).reshape(4096, 134)
    buckets = data[:, 6:].reshape(4096, 32, 4)
    assert np.all(buckets[:, :, 0].sum(axis=1) <= spp)
    np.testing.assert_allclose(data[:, 3:6], buckets[:, :, 1:].sum(axis=1), atol=1e-10)
    return ms, data[:, :3]/spp, data[:, 3:6]/spp, buckets


pilot_ms, _, _, pilot = trace(830, 128, 1)
start = perf_counter()
h = np.zeros((64, 32, 4))
np.add.at(h, tile, pilot)
means = h[:, :, 1:]/np.maximum(1, h[:, :, :1])
mat = means.transpose(0, 2, 1).reshape(192, 32)
mat -= mat.mean(axis=1, keepdims=True)
u, s, v = np.linalg.svd(mat, full_matrices=False)
fit_ms = 1000*(perf_counter()-start)
ranks = [0, 1, 4, 8, 32]
est = {k: [] for k in ranks}
rows = []
rng = random.Random(49)
for seed in range(901, 922):
    order = [0, 1]
    rng.shuffle(order)
    runs = {p: trace(seed, 16, p) for p in order}
    base_ms, base, _, _ = runs[0]
    probe_ms, rgb, indirect, buckets = runs[1]
    np.testing.assert_array_equal(base, rgb)
    for k in ranks:
        start = perf_counter()
        if k:
            counts = buckets[:, :, 0]
            weights = counts-counts.mean(axis=1, keepdims=True)
            proj = weights @ v[:k].T
            factors = (u[:, :k]*s[:k]).reshape(64, 3, k)
            correction = np.einsum("ij,icj->ic", proj, factors[tile])/16
        else:
            correction = 0.
        result = rgb-correction
        elapsed = 1000*(perf_counter()-start)
        est[k].append(indirect-correction)
        rows.append(dict(seed=seed, rank=k, ms=(probe_ms+elapsed if k else base_ms),
                         correction_ms=elapsed, mse=float(np.mean((result-a)*(result-b))),
                         shift=float(np.mean(result-rgb))))
report = dict(pilot_ms=pilot_ms, fit_ms=fit_ms, rows=rows, summary=[])
for k in ranks:
    sub = [r for r in rows if r["rank"] == k]
    summary = dict(rank=k, variance=float(np.var(est[k], axis=0, ddof=1).mean()),
                   ms=float(np.median([r["ms"] for r in sub])), mse=float(np.mean([r["mse"] for r in sub])),
                   shift=float(np.mean([r["shift"] for r in sub])))
    report["summary"].append(summary)
    print(summary)
print(pilot_ms, fit_ms)
Path("out/indirect-cv.json").write_text(json.dumps(report, indent=2)+"\n")
