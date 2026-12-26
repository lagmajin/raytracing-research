"""Compare fixed-point iteration with low-rank initialization at matched error."""
import json
import os
import time
from pathlib import Path

# BLAS thread setup must precede NumPy import.
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np


def run(width, albedo, seed, target=.001):
    rng=np.random.default_rng(seed)
    n=128
    x=(np.arange(n)+.5)/n
    k=np.exp(-((x[:,None]-x[None,:])/width)**2)
    k*=albedo/k.sum(axis=1,keepdims=True)
    source=np.exp(-((x-rng.uniform(.2,.4))/.045)**2)
    truth=np.linalg.solve(np.eye(n)-k,source)
    scale=np.linalg.norm(truth)
    def error(v):
        return float(np.linalg.norm(v-truth)/scale)
    start=time.perf_counter()
    ordinary=source.copy()
    i=0
    while error(ordinary)>target and i<512:
        ordinary=source+k@ordinary
        i+=1
    plain_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    u,s,v=np.linalg.svd(k,full_matrices=False)
    rank=8
    left=u[:,:rank]*s[:rank]
    right=v[:rank]
    reduced=np.eye(rank)-right@left
    setup_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    candidate=source+left@np.linalg.solve(reduced,right@source)
    j=0
    while error(candidate)>target and j<512:
        candidate=source+k@candidate
        j+=1
    reduced_ms=(time.perf_counter()-start)*1000
    assert error(ordinary)<=target and error(candidate)<=target
    return dict(width=width,albedo=albedo,seed=seed,target=target,plain_steps=i,
                corrected_steps=j,plain_error=error(ordinary),corrected_error=error(candidate),
                plain_ms=plain_ms,setup_ms=setup_ms,reduced_ms=reduced_ms)


def reuse(width, albedo, seed, frames, target=.001):
    rng=np.random.default_rng(seed)
    n=128
    x=(np.arange(n)+.5)/n
    k=np.exp(-((x[:,None]-x[None,:])/width)**2)
    k*=albedo/k.sum(axis=1,keepdims=True)
    sources=[np.exp(-((x-c)/.045)**2) for c in rng.uniform(.15,.85,frames)]
    truths=np.linalg.solve(np.eye(n)-k,np.stack(sources,axis=1)).T
    def iterate(initial, source, truth):
        result=initial.copy()
        steps=0
        scale=np.linalg.norm(truth)
        while np.linalg.norm(result-truth)>target*scale and steps<512:
            result=source+k@result
            steps+=1
        assert np.linalg.norm(result-truth)<=target*scale
        return steps
    start=time.perf_counter()
    ordinary=sum(iterate(s,s,t) for s,t in zip(sources,truths))
    plain_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    u,s,v=np.linalg.svd(k,full_matrices=False)
    left=u[:,:8]*s[:8]
    right=v[:8]
    reduced=np.eye(8)-right@left
    setup_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    corrected=0
    for source,truth in zip(sources,truths):
        initial=source+left@np.linalg.solve(reduced,right@source)
        corrected+=iterate(initial,source,truth)
    solve_ms=(time.perf_counter()-start)*1000
    return dict(width=width,albedo=albedo,seed=seed,frames=frames,
                plain_steps=ordinary,corrected_steps=corrected,plain_ms=plain_ms,
                setup_ms=setup_ms,solve_ms=solve_ms,total_ms=setup_ms+solve_ms)


def main():
    rows=[run(w,a,s) for w in (.08,.4) for a in (.7,.95) for s in (101,211,307,401,503)]
    p=Path("out/lowrank-equal-error.json")
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for w in (.08,.4):
        for a in (.7,.95):
            group=[r for r in rows if r["width"]==w and r["albedo"]==a]
            med=lambda k: round(float(np.median([r[k] for r in group])),5)
            print(w,a,"steps",med("plain_steps"),med("corrected_steps"),"ms",med("plain_ms"),med("setup_ms"),med("reduced_ms"))
    repeated=[reuse(w,a,s,f) for w in (.08,.4) for a in (.7,.95)
              for f in (1,4,16,64) for s in (101,211,307,401,503)]
    Path("out/lowrank-amortized.json").write_text(json.dumps(repeated,indent=2,allow_nan=False)+"\n")
    for w in (.08,.4):
        for a in (.7,.95):
            for f in (1,4,16,64):
                g=[r for r in repeated if r["width"]==w and r["albedo"]==a and r["frames"]==f]
                print("reuse",w,a,f,"ms",round(float(np.median([r["plain_ms"] for r in g])),4),
                      round(float(np.median([r["total_ms"] for r in g])),4),
                      "wins",sum(r["total_ms"]<r["plain_ms"] for r in g))


if __name__=="__main__":
    main()
