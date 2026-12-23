from pathlib import Path
import json,numpy as np
rows=json.loads(Path("out/dag/results.json").read_text())
print("scene id reference% delta peak changed gpu50/95 base50/95 ratio50 ratio25/75")
for scene in sorted({r["scene"] for r in rows}):
    for variant in (16,17):
        g=[r for r in rows if r["scene"]==scene and r["variant"]==variant]
        a,b=(np.array([r[k] for r in g]) for k in ("gpu","baseline"))
        print(scene,variant,round(100*np.mean([r["error"] for r in g]),4),
              "%.3g"%max(r["delta"] for r in g),"%.3g"%max(r["peak"] for r in g),
              sum(r["changed"] for r in g),
              *np.round([*np.percentile(a,[50,95]),*np.percentile(b,[50,95]),
                        *np.percentile(a/b,[50,25,75])],5))
