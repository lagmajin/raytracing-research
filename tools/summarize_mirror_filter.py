"""Summary of randomized, paired moving-mirror streams."""
import numpy as np
from pathlib import Path
import json,sys
def summarize(path):
    data=json.loads(Path(path).read_text())
    groups={}
    for row in data:
        cfg=(row.get("spp",4),)+tuple(row[k] for k in ("mode","passes","sigma"))
        key=row["seed"]
        group=groups.setdefault(cfg,{})
        assert key not in group
        group[key]=row
    base=groups[4,0,0,0]
    print("spp mode pass sigma    MSE  edge  bulk temporal  GPUus filterus wallus ratioGPU wins")
    for cfg,group in sorted(groups.items()):
        assert group.keys()==base.keys()
        def column(name,g=group):
            return np.array([g[i][name] for i in sorted(base)])
        scores=[np.mean(column(m))*1e4 for m in ("mse","edge","bulk","temporal")]
        times=[np.median(column(m))*1e3 for m in ("gpu","filter","wall")]
        print("%2d %2d %2d %4.2f"%cfg," ".join("%6.2f"%x for x in scores+times),
              "%.3f"%np.median(column("gpu")/column("gpu",base)),
              np.sum(column("mse")<column("mse",base)))

if __name__=="__main__":
    summarize(sys.argv[1])
