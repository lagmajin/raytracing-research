"""Select a proposal offline using full-frame error and report unused seeds."""
import json
import statistics as st
from pathlib import Path
root=Path("out/lighting")
def load(tag):
    return json.loads((root/f"{tag}.json").read_text())
def mean(rows,key):
    return st.mean(x[key] for x in rows)
def summarize(rows):
    return [round(mean(rows,k)*100,3) for k in ("full","edge")]+[
        round(st.median(x[k] for x in rows),4) for k in ("ms","wall_ms")]

decisions=[]
for tag in ("gpu-light","gpu-camera","cpu-camera"):
    rows=load(tag)
    for name,spp in sorted(set((r["scene"],r["spp"]) for r in rows)):
        group=[r for r in rows if r["scene"]==name and r["spp"]==spp]
        limit=82 if tag=="gpu-light" else 61
        train=[r for r in group if r["seed"]<=limit]
        test=[r for r in group if r["seed"]>limit]
        def subset(g,opt):
            return [r for r in g if r["option"]==opt]
        options=sorted(set(x["option"] for x in train))
        chosen=min(options,key=lambda opt:mean(subset(train,opt),"cross_mse"))
        base="cos" if tag=="gpu-light" else "iid"
        score=mean(subset(test,chosen),"full")/mean(subset(test,base),"full")
        decisions.append(dict(backend=tag,scene=name,spp=spp,choice=chosen,
                              test_relative_rmse_ratio=score,pilot_wall_ms=sum(r["wall_ms"] for r in train)))
        print(tag,name,spp,chosen,round(score,3))
        if tag=="gpu-light":
            print([summarize(subset(group,o)) for o in ("cos",":pick",":lit")])
(root/"choices.json").write_text(json.dumps(decisions,indent=2)+"\n")
for backend in ["gpu","cpu"]:
    rows=load(backend+"-camera")+load(backend+"-baseline")
    for name in ["cornell","wire","small"]:
        for opt in ("legacy","iid","pair","strata"):
            print(backend,name,opt,[summarize([r for r in rows if r["scene"]==name and
                r["option"]==opt and r["spp"]==n]) for n in (16,64)])
