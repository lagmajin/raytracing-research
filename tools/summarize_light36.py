"""Compute sample variance across seeds separately from reference errors."""
from bench_light36 import root,np,json
import sys
def summarize(tag,folder=root):
    rows=json.loads((folder/(tag+".json")).read_text())
    result=[]
    for device,method in sorted({(r["device"],r["method"]) for r in rows}):
        g=[r for r in rows if r["method"]==method and r["device"]==device]
        x=np.stack([np.load(folder/f"{tag}-{device}-{method}-{r['seed']}.npy") for r in g])
        assert len(g)>1 and len(set(r["seed"] for r in g))==len(g)
        var=x.var(axis=0,ddof=1).mean()
        t=np.array([np.median(r["ms"]) for r in g])
        m=dict(device=device,method=method,seeds=len(g),variance=float(var),median_ms=float(np.median(t)),
               min_ms=float(t.min()),max_ms=float(t.max()),negative=sum(r["negative"] for r in g))
        for key in ("l2","mse","mean","p99","bounce","shadow","cv_ms","setup"):
            m[key]=float(np.mean([r[key] for r in g]))
        result.append(m)
        print(device,method,*np.round([m[k] for k in ("median_ms","l2","variance","mse","mean","cv_ms","negative")],6))
    (folder/(tag+"-summary.json")).write_text(json.dumps(result,indent=1)+"\n")
if __name__=="__main__":
    summarize(sys.argv[1])
