"""Recompute paired timings without the renderer, GPU, or Mitsuba."""
from pathlib import Path
import json
import numpy as np

root=Path("docs/measurements/embree/workers")

def load(name):
    return json.loads((root/(name+".json")).read_text())

def pairs(rows,a,b,selector,shape):
    def samples(name):
        group=sorted((r for r in rows if selector(r)==name),key=lambda r:r["seed"])
        ids=[r["seed"] for r in group]
        assert len(set(ids))==len(ids)
        t=np.array([r["ms"] for r in group])
        assert t.shape==shape and np.all(np.isfinite(t)) and np.min(t)>0
        return ids,np.median(t,axis=1),np.array([r["mse"] for r in group])
    x,t,ex=samples(a)
    y,u,ey=samples(b)
    assert x==y
    indices=np.random.default_rng(253).integers(0,len(x),(20000,len(x)))
    ratios=t/u
    ci=np.quantile(np.median(ratios[indices],axis=1),[.025,.975],axis=0)
    mse_ci=np.quantile(ey[indices].mean(axis=1)/ex[indices].mean(axis=1),[.025,.975])
    return dict(speedup=np.median(ratios,axis=0).tolist(),interval=ci.tolist(),
                wins=np.sum(t>u,axis=0).tolist(),mse_ratio=ey.mean()/ex.mean(),mse_interval=mse_ci.tolist())

def summarize():
    result={}
    for scene in ("0-64","224-64","224-128"):
        rows=load(scene)
        assert len(rows)==112 and max(r["across_engines"] for r in rows)==0
        for n in (1,2,4,8,12,16,24):
            group=[r for r in rows if r["workers"]==n]
            result[f"{scene}-{n}"]=pairs(group,"bvh8","pad",lambda r:r["engine"],(8,13))
    for name,seeds in (("reinvest",8),("holdout",24),("ablation",24)):
        rows=load(name)
        anchor="lane10" if name=="ablation" else "base8"
        for item in load(name+"-summary"):
            key=item["method"]
            if key==anchor:
                continue
            r=pairs(rows,anchor,key,lambda row:row["method"],(seeds,31,2))
            np.testing.assert_allclose(r["speedup"],item["speedup"],rtol=1e-10)
            np.testing.assert_allclose(r["mse_ratio"],item["mse_ratio"],rtol=1e-10)
            result[f"{name}-{key}"]=r
    return result

if __name__=="__main__":
    print(json.dumps(summarize(),indent=1,allow_nan=False))
