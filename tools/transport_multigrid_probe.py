"""Two-level residual correction on synthetic diffuse transport (Issue #34)."""
import json
import os
import time
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="1"
import numpy as np


def components(k):
    """Undirected connectivity of nonzero couplings in an already built K."""
    n=len(k)
    labels=np.full(n,-1,dtype=int)
    graph=(k!=0)|(k.T!=0)
    group=0
    for root in range(n):
        if labels[root]>=0:
            continue
        labels[root]=group
        stack=[root]
        while stack:
            node=stack.pop()
            for nxt in np.flatnonzero(graph[node] & (labels<0)):
                labels[nxt]=group
                stack.append(int(nxt))
        group+=1
    return labels


def trial(albedo,width,wall,seed,misalign=False,protected=False):
    n=128
    x=(np.arange(n)+.5)/n
    k=np.exp(-((x[:,None]-x[None,:])/width)**2)
    cut=63 if misalign else 64
    side=np.arange(n)<cut
    if wall:
        k[side[:,None]!=side[None,:]]=0
    k*=albedo/k.sum(axis=1,keepdims=True)
    rng=np.random.default_rng(seed)
    source=np.exp(-((x-rng.uniform(.2,.4))/.045)**2)
    if wall:
        source[~side]=0
    system=np.eye(n)-k
    reference=np.linalg.solve(system,source)
    # Piecewise-constant prolongation, area-weighted restriction.
    start=time.perf_counter()
    labels=components(k) if protected=="auto" else None
    component_ms=(time.perf_counter()-start)*1000
    groups=[]
    for i in range(n):
        separated=(i>0 and ((protected is True and wall and i==cut) or
                            (labels is not None and labels[i]!=labels[i-1])))
        if not groups or len(groups[-1])==2 or separated:
            groups.append([])
        groups[-1].append(i)
    p=np.zeros((n,len(groups)))
    for group,ids in enumerate(groups):
        p[ids,group]=1
    restriction=p.T/np.sum(p,axis=0)[:,None]
    start=time.perf_counter()
    coarse=restriction@system@p
    setup=(time.perf_counter()-start)*1000
    start=time.perf_counter()
    coarse_inverse=np.linalg.solve(coarse,np.eye(len(groups)))
    inverse_setup=(time.perf_counter()-start)*1000
    norm=np.linalg.norm(reference)
    def measure(v):
        return float(np.linalg.norm(v-reference)/norm)
    steps={}
    for method in ("fixed","two_level","cached_inverse"):
        v=source.copy()
        errors=[]
        leaks=[]
        start=time.perf_counter()
        for iteration in range(16):
            v=source+k@v
            if method in ("two_level","cached_inverse"):
                residual=source-system@v
                rhs=restriction@residual
                correction=(np.linalg.solve(coarse,rhs) if method=="two_level" else coarse_inverse@rhs)
                v+=p@correction
            errors.append(measure(v))
            leaks.append(float(np.max(np.abs(v[~side]))) if wall else 0)
        elapsed=(time.perf_counter()-start)*1000
        steps[method]=dict(errors=errors,leaks=leaks,ms=elapsed,
                           leak=float(np.max(np.abs(v[~side]))) if wall else 0)
    return dict(albedo=albedo,width=width,wall=wall,misalign=misalign,protected=protected,seed=seed,component_ms=component_ms,setup_ms=setup,inverse_setup_ms=inverse_setup,
                coarse_bytes=coarse.nbytes,prolongation_bytes=p.nbytes,methods=steps)


def main():
    rows=[trial(a,w,wall,s,misalign,protected) for a in (.7,.95) for w in (.08,.4)
          for wall,misalign,protected in ((False,False,False),(True,False,False),
                                          (True,True,False),(True,True,True),(True,True,"auto"))
          for s in (101,211,307)]
    p=Path("out/transport-multigrid.json")
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(rows,indent=2,allow_nan=False)+"\n")
    for row in rows[:8]:
        a=row["methods"]["fixed"]
        b=row["methods"]["two_level"]
        print(row["albedo"],row["width"],"wall",row["wall"],
              "error4",round(a["errors"][3],6),round(b["errors"][3],6),
              "ms16",round(a["ms"],3),round(b["ms"],3))


if __name__=="__main__":
    main()
