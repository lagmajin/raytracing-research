from pathlib import Path
import json,statistics as st
import numpy as np
root=Path("out/transport")
for file in ["cpu","gpu","held"]:
    if not (root/f"{file}.json").is_file():continue
    rows=json.loads((root/f"{file}.json").read_text())
    for name in sorted(set(r["scene"] for r in rows)):
        print(file,name,"error%/median ms")
        for m in ["uniform","power","spatial","tree"]:
            cells=[]
            for q,f in [(0,0),(1,0),(0,1),(1,1)]:
                g=[r for r in rows if r["scene"]==name and r["method"]==m and r["path"]==q and r["special"]==f]
                if g:
                    cells.append("%.3f/%.4f"%(100*st.mean(r["error"] for r in g),st.median(r["ms"] for r in g)))
            print(m,*cells)
    for f in [False,True]:
        g=[r for r in rows if r["special"]==f and r["method"] in ("uniform","tree")]
        if g and "pso_ms" in g[0]:
            print(f,"PSO",st.median(r["pso_ms"] for r in g),"max",max(r.get("delta_max",0) for r in g),
                  "rel",max(r.get("delta_rel",0) for r in g))
