from pathlib import Path
import json,sys
import numpy as np

rows=json.loads(Path(sys.argv[1]).read_text())
print("scene mode accepted fresh% full% roiFresh% roi% large sphere% cube% gpu baseline pairedRatio wall p95 rays")
for name in sorted({r["scene"] for r in rows}):
    for mode in sorted({r["mode"] for r in rows}):
        g=[r for r in rows if r["scene"]==name and r["mode"]==mode]
        def col(k):
            return np.asarray([r[k] for r in g])
        vals=[col("accepted").mean(),*[100*col(k).mean() for k in ("fresh","full","roi_fresh","roi")],
              col("large").mean(),100*col("sphere").mean(),100*col("cube").mean(),
              np.median(col("gpu")),np.median(col("base_gpu")),np.median(col("gpu")/col("base_gpu")),
              np.median(col("wall")),np.percentile(col("wall"),95),col("bounce").mean()]
        print(name,mode,*[round(float(x),4) for x in vals])
