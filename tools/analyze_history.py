import json
import sys
from pathlib import Path
import numpy as np

rows = json.loads(Path(sys.argv[1]).read_text())
groups = {}
print("mode median_ms mean_mse first last3 reveal delta reused bytes mask")
for key in sorted({r["mode"] for r in rows}):
    runs = sorted((r for r in rows if r["mode"] == key), key=lambda r: r["seed"])
    def values(field):
        return np.array([r[field] for r in runs])
    mse = values("mse")
    ms = values("ms").mean(axis=1)
    groups[key] = (ms, mse.mean(axis=1))
    print(key, *(f"{v:.6g}" for v in (
        np.median(ms), mse.mean(), mse[:,0].mean(), mse[:,3:].mean(),
        values("reveal_mse").mean(), values("delta_mse").mean(),
        values("reused")[:,1:].mean(), values("history_bytes")[0], values("reveal_pixels")[0])))
t, e = groups["0-4"]
for key, (ms, mse) in groups.items():
    print(key, "paired faster & lower MSE", ((ms<t)&(mse<e)).sum(), "/", len(t))
for axis, target in enumerate((np.median(t), e.mean())):
    points = sorted((np.median(ms), mse.mean())[::1-2*axis]
                    for k,(ms,mse) in groups.items() if k.startswith("2-"))
    x,y = zip(*points)
    if x[0] <= target <= x[-1]:
        print("interpolated", ("MSE at baseline time", "ms at baseline MSE")[axis],
              np.interp(target,x,y))
