"""Measure amortization of a fixed transport operator for moving emitters."""
import argparse
import json
import time
from pathlib import Path

import numpy as np


def trial(n, albedo, width, rank, frames):
    x = (np.arange(n)+.5)/n
    k = np.exp(-((x[:, None]-x[None, :])/width)**2)
    k *= albedo/k.sum(axis=1, keepdims=True)
    system = np.eye(n)-k
    centers = np.linspace(.15,.85,frames)
    sources = np.exp(-((x[:, None]-centers[None, :])/.045)**2)
    start = time.perf_counter()
    exact = np.linalg.solve(system, sources)
    dense_ms = (time.perf_counter()-start)*1000
    start = time.perf_counter()
    u, singular, vh = np.linalg.svd(k, full_matrices=False)
    left = u[:, :rank]*singular[:rank]
    right = vh[:rank]
    reduced = np.eye(rank)-right@left
    setup_ms = (time.perf_counter()-start)*1000
    start = time.perf_counter()
    approx = sources + left@np.linalg.solve(reduced, right@sources)
    solve_ms = (time.perf_counter()-start)*1000
    error = np.linalg.norm(approx-exact,axis=0)/np.linalg.norm(exact,axis=0)
    return dict(n=n,albedo=albedo,width=width,rank=rank,frames=frames,
                dense_ms=dense_ms,setup_ms=setup_ms,reduced_ms=solve_ms,
                total_ms=setup_ms+solve_ms, median_error=float(np.median(error)),
                max_error=float(np.max(error)), dense_bytes=system.nbytes,
                factors_bytes=left.nbytes+right.nbytes+reduced.nbytes)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,default=Path("out/lowrank-reuse.json"))
    args=p.parse_args()
    # Dense solve is batched too, so it factors the matrix once per trial.
    rows=[trial(128,a,w,r,f) for a in (.7,.95) for w in (.08,.4)
          for r in (4,8,16) for f in (1,16,64)]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for row in rows:
        if row["frames"]==64:
            print(row["albedo"],row["width"],row["rank"],
                  "err",round(row["max_error"],6),"dense/setup/reduced ms",
                  *(round(row[k],3) for k in ("dense_ms","setup_ms","reduced_ms")))


if __name__=="__main__":
    main()
