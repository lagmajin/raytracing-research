"""Aggregate matched, in-process measurements. One row per seed, pose and candidate."""
import json,sys
from pathlib import Path
import numpy as np
import argparse

def aggregate(rows):
    result=[]
    for scene in ["all",*sorted({r["scene"] for r in rows})]:
        data=[r for r in rows if scene=="all" or r["scene"]==scene]
        for mode in sorted({r["mode"] for r in data}):
            group=[r for r in data if r["mode"]==mode]
            n=len(group)
            assert n*8==len(data)
            paired=np.array([r["times"] for r in group])
            baseline=np.array([r["baseline"] for r in group])
            relative=np.median(paired/baseline,axis=1)
            ms=np.median(paired,axis=1)
            report=dict(scene=scene,mode=mode,n=n,dispatch=np.median(ms[:,0]),wall=np.median(ms[:,1]),
                dispatch_ratio=np.median(relative[:,0]),wall_ratio=np.median(relative[:,1]),
                accepted=np.mean([r["accepted"] for r in group]),zero=sum(r["zero"] for r in group)/sum(r["accepted"] for r in group),
                max_check=max(r["max_check"] or 0 for r in group) if mode!=13 else None)
            for metric in ("mse","roi","large","l2","bias"):
                after=np.array([r[metric] for r in group])
                before=np.array([r["reference"][metric] for r in group])
                report[metric]=after.mean()
                report[metric+"_fresh"]=before.mean()
                if metric in ("mse","roi"):
                    report[metric+"_ratio"]=after.mean()/before.mean()
                    report[metric+"_wins"]=int((after<before).sum())
            result.append(report)
    return result

def display(result):
    for row in result:
        if row["scene"]=="all":
            print(row["mode"],*(f"{row[k]:.5f}" for k in ("mse_ratio","roi_ratio","large","dispatch_ratio","wall_ratio")))
    for name in sorted({r["scene"] for r in result if r["scene"]!="all"}):
        group=[r for r in result if r["scene"]==name]
        print(name,*(round(r["roi_ratio"],3) for r in group))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--path",type=Path,default=Path("out/reflection/clamp"))
    p.add_argument("--partial",action="store_true")
    args=p.parse_args()
    files=sorted(args.path.glob("pairs-*.json"))
    if not args.partial:
        assert len(files)==12
    rows=[r for f in files for r in json.loads(f.read_text())]
    assert len(rows)==len(files)*64==len({(r["scene"],r["mode"],r["seed"]) for r in rows})
    results=aggregate(rows)
    display(results)
    if not args.partial:
        (args.path/"paired-summary.json").write_text(json.dumps(results,indent=1,allow_nan=False)+"\n")
