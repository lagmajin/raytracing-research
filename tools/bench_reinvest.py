"""Measure real 128² DXR budgets. No inverse-spp or linear-time extrapolation."""
import json, random, subprocess
import numpy as np
from bench_embree import root, seeds, reference, read_pfm
from bench_embree_large import terrain
from bench_guard_dxr import tree, methods

def report(rows,keys):
    output=[]
    for key in keys:
        group=sorted((r for r in rows if r["method"]==key),key=lambda r:r["seed"])
        t=np.median([r["ms"] for r in group],axis=1)
        e=np.asarray([r["mse"] for r in group])
        if not output:
            std=t
            error=e
        joint=(t<std) & (e<error)[:,None]
        ratios=std/t
        info=dict(method=key,median_ms=np.median(t,axis=0).tolist(),speedup=np.median(ratios,axis=0).tolist(),
                  joint_wins=joint.sum(axis=0).tolist(),mse_ratio=e.mean()/error.mean(),
                  l2=np.mean([r["l2"] for r in group]),mse=e.mean())
        print(key,info,flush=True)
        output.append(info)
    return output

def run(holdout=False,ablation=False):
    folder=root/"workers-224-128"
    folder.mkdir(exist_ok=True)
    path=folder/"input.rt"
    src=terrain(224).read_text().replace("size 64 64","size 128 128")
    if path.exists() and path.read_text()!=src:
        raise ValueError("scene changed")
    path.write_text(src)
    ref,floor=reference(path,folder,1024,batch_triangles=True)
    target=folder/"reinvest.pfm"
    rows=[]
    options={"base8":(8,tree),"lane8":(8,methods["lanes"])}
    options.update({f"combined{n}":(n,methods["combined"]) for n in (8,12,16)})
    if holdout:
        options={"base8":options["base8"],"combined12":options["combined12"],
                 "combined10":(10,methods["combined"]),
                 "two10":(10,methods["combined"].replace("--sample-lanes 4","--sample-lanes 2"))}
    tag="holdout" if holdout else "reinvest"
    if ablation:
        tag="ablation"
        options={"lane10":(10,tree+" --sample-lanes 2"),
                 "two10":(10,methods["combined"].replace("--sample-lanes 4","--sample-lanes 2"))}
    for seed in (range(31001,31025) if holdout or ablation else seeds):
        order=list(options)
        random.Random(seed).shuffle(order)
        for key in order:
            n,flags=options[key]
            cmd=["build/rt_dxr",path,target,str(n),str(seed),"6",*flags.split(),"--resident","31","--no-stats"]
            subprocess.run(cmd,stdout=subprocess.DEVNULL,check=True)
            x=read_pfm(target).astype(float)
            meta=json.loads(target.with_suffix(".pfm.json").read_text())
            times=np.asarray(meta["resident_ms"])
            assert times.shape==(31,2) and times.min()>0 and np.isfinite(x).all()
            assert meta["sample_lanes"]==(1 if key=="base8" else 2 if key in ("two10","lane10") else 4)
            rows.append(dict(method=key,seed=seed,spp=n,flags=flags,adapter=meta["adapter"],
                             ms=times.tolist(),l2=np.linalg.norm(x-ref)/np.linalg.norm(ref),
                             bias=np.mean(x-ref),mse=np.mean((x-ref)**2),ref_mse=floor))
        (folder/(tag+".json")).write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
        print(seed,flush=True)
    (folder/(tag+"-summary.json")).write_text(json.dumps(report(rows,options),indent=1)+"\n")

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--holdout",action="store_true")
    mode.add_argument("--ablation",action="store_true")
    run(**vars(parser.parse_args()))
