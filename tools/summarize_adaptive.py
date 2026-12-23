"""Mean relative L2 %, median GPU ms and product of mean squared error ratio and ms."""
from pathlib import Path
import json, statistics as st, sys
for file in sys.argv[1:]:
    rows=json.loads(Path(file).read_text())
    for name in sorted({r["scene"] for r in rows}):
        print(name)
        if "baseline" in rows[0]:
            for b in ("full","tree","uniform"):
                g=[r for r in rows if r["scene"]==name and r["baseline"]==b]
                if not g: continue
                def gpu(k):
                    return [v[0] for r in g for v in r[k]]
                a,c=gpu("resident_ms"),gpu("baseline_ms")
                ratios=[x/y for x,y in zip(a,c)]
                q=st.quantiles(ratios,n=4)
                print(b,len(a),"%.4f %.4f ratio %.3f [%.3f,%.3f]" %
                      (st.median(a),st.median(c),q[1],q[0],q[2]))
            continue
        groups={}
        for r in rows:
            if r["scene"]==name:
                groups.setdefault((r["method"],r["mode"],r["spp"]),[]).append(r)
        for key,g in sorted(groups.items()):
            ms=st.median(x["ms"] for x in g)
            errors=[100*x["error"] for x in g]
            print(*key,"%.3f %.4f %.2f %+.3f" % (st.mean(errors),ms,
                  ms*st.mean(e**2 for e in errors),100*st.mean(x["bias"] for x in g)))
