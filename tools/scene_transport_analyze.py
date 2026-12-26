"""Analyze a scene-derived discrete patch transport matrix."""
import argparse
import json
import os
import struct
import time
from pathlib import Path
os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="1"
import numpy as np


def read(path):
    raw=Path(path).read_bytes()
    if len(raw)<16:
        raise ValueError("truncated matrix header")
    n,cells,samples,seed=struct.unpack_from("<IIII",raw)
    if n<1 or n>4096 or not 1<=cells<=16 or not 1<=samples<=4096 or n%(cells*cells) or len(raw)!=16+8*(n+n*n):
        raise ValueError("invalid matrix length")
    values=np.frombuffer(raw,dtype="<f8",offset=16)
    e=values[:n].copy()
    k=values[n:].reshape(n,n).copy()
    if not np.isfinite(values).all() or np.min(k)<0 or np.min(e)<0:
        raise ValueError("expected finite nonnegative data")
    return e,k,cells


def analyze(e,k,group_size):
    n=len(e)
    if n%group_size:
        raise ValueError("group size must divide patch count")
    p=np.zeros((n,n//group_size))
    p[np.arange(n),np.arange(n)//group_size]=1
    r=p.T/group_size
    a=np.eye(n)-k
    q=float(np.max(k.sum(axis=1)))
    rho=float(np.max(np.abs(np.linalg.eigvals(k))))
    truth=np.linalg.solve(a,e)
    start=time.perf_counter()
    coarse=r@a@p
    setup=(time.perf_counter()-start)*1000
    out={}
    for mode in ("fixed","coarse"):
        v=e.copy()
        curve=[]
        start=time.perf_counter()
        for _ in range(16):
            v=e+k@v
            if mode=="coarse":
                v+=p@np.linalg.solve(coarse,r@(e-a@v))
            curve.append(float(np.linalg.norm(v-truth)/np.linalg.norm(truth)))
        out[mode]=dict(errors=curve,ms=(time.perf_counter()-start)*1000,
                       minimum=float(v.min()))
    return dict(patches=n,group_size=group_size,row_sum_max=q,spectral_radius=rho,
                matrix_bytes=k.nbytes,coarse_bytes=coarse.nbytes,setup_ms=setup,methods=out)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("matrix",type=Path)
    p.add_argument("--cells",type=int,required=True,
                   help="cells per axis used when constructing the matrix")
    p.add_argument("--output",type=Path,default=Path("out/scene-transport-analysis.json"))
    args=p.parse_args()
    e,k,cells=read(args.matrix)
    if args.cells!=cells:
        p.error("cells must match the matrix construction")
    face=args.cells**2
    # Do not combine patches from separate input faces.
    rows=[analyze(e,k,g) for g in (1,4,16) if face%g==0]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    for row in rows:
        print("group",row["group_size"],"rho",round(row["spectral_radius"],5),
              "err4",[round(row["methods"][m]["errors"][3],7) for m in ("fixed","coarse")],
              "ms16",[round(row["methods"][m]["ms"],4) for m in ("fixed","coarse")])


if __name__=="__main__":
    main()
