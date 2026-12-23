"""Report ratios within a paired seed (and frame for CPU)."""
import json,sys
from pathlib import Path
import numpy as np

def summarize(file):
    rows=json.loads(Path(file).read_text())
    groups={}
    for r in rows:
        key=(r.get("engine","gpu"),r["spp"],r.get("neighbors",r.get("mode")))
        group=groups.setdefault(key,{})
        pair=(r["seed"],r.get("frame",0))
        assert pair not in group
        group[pair]=r
    print("engine spp method count MSE*1e4 time_ms speedup_vs_same_spp p10 p90 primary_ratio")
    for key,g in sorted(groups.items()):
        engine,s,m=key
        base=groups[engine,s,0]
        assert base.keys()==g.keys()
        def column(name,group=g):
            return np.array([group[k][name] for k in sorted(g)])
        def times(group):
            return column("gpu",group) if engine=="gpu" else np.median(column("ms",group),axis=1)
        ratio=times(base)/times(g)
        if engine=="gpu":
            rays=column("samples").mean()/s if m else 1.
        else:
            rays=column("primary").mean()/column("primary",base).mean()
        print(*key,len(g),*np.round([column("mse").mean()*1e4,np.median(times(g)),
              *np.percentile(ratio,[50,10,90]),rays],5))

if __name__=="__main__":
    for file in sys.argv[1:]:
        summarize(file)
