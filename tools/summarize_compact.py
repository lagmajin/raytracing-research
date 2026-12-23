from pathlib import Path
import json,statistics as st
rows=[]
for run in ("compact8","compact8-repeat"):
    for folder in ("","layers"):
        rows+=json.loads((Path("out")/run/folder/"results.json").read_text())
for name in sorted(set(x["scene"] for x in rows)):
    print(name)
    for method in ("base-fixed","base-near","base-auto","leaf-fixed","fp32-fixed","fp32-near","fp32-auto"):
        g=[x for x in rows if x["scene"]==name and x["method"]==method]
        assert len(g)==10 and all(x["avx2"] for x in g)
        print(method,*[round(st.median(x[k] for x in g),4) for k in
              ("render_ms","build_ms","bvh_active_bytes","box_tests","primitive_tests","err")],
              round(st.median(x["render_ms"] for x in g[5:]),3))
