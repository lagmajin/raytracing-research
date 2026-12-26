"""Residual stopping bound for a row-substochastic synthetic transport matrix."""
import json
import os
import time
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="1"
import numpy as np


def run(width, albedo, seed, method, target=.001):
    rng=np.random.default_rng(seed)
    x=(np.arange(128)+.5)/128
    k=np.exp(-((x[:,None]-x[None,:])/width)**2)
    k*=albedo/k.sum(axis=1,keepdims=True)
    source=np.exp(-((x-rng.uniform(.2,.4))/.045)**2)
    truth=np.linalg.solve(np.eye(128)-k,source)
    # Matrix multiplication is not outward rounded. The result below is a
    # practical estimate, not a formal floating-point certificate.
    q=float(np.max(np.sum(np.abs(k),axis=1)))
    assert q<1
    start=time.perf_counter()
    value=source.copy()
    if method=="lowrank":
        u,s,v=np.linalg.svd(k,full_matrices=False)
        left=u[:,:8]*s[:8]
        right=v[:8]
        value=source+left@np.linalg.solve(np.eye(8)-right@left,right@source)
    setup_ms=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    for count in range(20001):
        residual=source+k@value-value
        bound=float(np.max(np.abs(residual))/(1-q))
        denominator=float(np.max(np.abs(value)))-bound
        if denominator>0 and bound<=target*denominator:
            break
        # Reuse the just-computed residual, avoiding a second matrix action.
        value=value+residual
    else:
        raise RuntimeError("did not converge")
    elapsed=(time.perf_counter()-start)*1000
    true_error=float(np.linalg.norm(value-truth,np.inf)/np.linalg.norm(truth,np.inf))
    assert true_error <= target*(1+1e-8)
    return dict(width=width,albedo=albedo,seed=seed,method=method,iterations=count,
                residual_evaluations=count+1,estimated_bound=bound/denominator,
                true_error=true_error,setup_ms=setup_ms,iteration_ms=elapsed)


def main():
    rows=[run(w,a,s,m) for w in (.08,.4) for a in (.7,.95)
          for s in (101,211,307,401,503) for m in ("plain","lowrank")]
    path=Path("out/lowrank-residual-bound.json")
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for w in (.08,.4):
        for a in (.7,.95):
            for method in ("plain","lowrank"):
                g=[r for r in rows if r["width"]==w and r["albedo"]==a and r["method"]==method]
                print(w,a,method,"steps",np.median([r["iterations"] for r in g]),
                      "setup",round(float(np.median([r["setup_ms"] for r in g])),4),
                      "iterate",round(float(np.median([r["iteration_ms"] for r in g])),4),
                      "max error",round(max(r["true_error"] for r in g),7))


if __name__=="__main__":
    main()
