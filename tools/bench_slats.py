"""Partial visibility of 36 area emitters through black foreground slats."""
from pathlib import Path
import json, random, subprocess
import numpy as np
from bench_embree import base, root, reference, read_pfm, seeds, cpu_flags

flags=base.replace(" --guard-cv","")+" --terminal-nee --prefix-depth 3 --grid-fit --digit-shift"
methods={"off":"","guard":" --guard-bvh","fraction":" --guard-fraction"}

def slats(ratio):
    text=Path("scenes/many_lights.rt").read_text()
    if ratio==0:
        return text
    text=text.rstrip()+"\nmaterial blind diffuse 0 0 0\n"
    for j in range(80):
        x=-2.8+.07*j
        text+=f"quad blind {x:.9f} 1.77 3.6 {ratio*.07:.9f} 0 0 0 1.65 0\n"
    return text

def bench(ratio):
    folder=root/f"slats-{int(ratio*100)}"
    folder.mkdir(exist_ok=True)
    path=folder/"input.rt"
    text=slats(ratio)
    if path.exists() and path.read_text()!=text:
        raise ValueError("Use a fresh folder")
    path.write_text(text)
    ref,floor=reference(path,folder,2048)
    target=folder/"image.pfm"
    rows=[]
    for seed in seeds:
        order=list(methods)
        random.Random(seed).shuffle(order)
        for dev in ("cpu","gpu"):
            for key in order:
                opts=flags+methods[key]
                if dev=="cpu":
                    cmd=["build/rt_render",path,target,"8",str(seed),"6",*cpu_flags,"--resident","7"]
                else:
                    opts=opts.replace("--guard-bvh","--guard-tree")+" --sample-lanes 4"
                    cmd=["build/rt_dxr",path,target,"8",str(seed),"6","--resident","31","--no-stats"]
                subprocess.run(cmd+opts.split(),check=True,stdout=subprocess.DEVNULL)
                image=read_pfm(target).astype(float)
                meta=json.loads(target.with_suffix(".pfm.json").read_text())
                times=np.asarray(meta["resident_ms"])
                if dev=="gpu":
                    times=times[:,0]
                assert times.shape==((7,) if dev=="cpu" else (31,)) and times.min()>0
                assert np.isfinite(image).all()
                np.save(folder/f"{dev}-{key}-{seed}.npy",image.astype(np.float32))
                rows.append(dict(device=dev,method=key,seed=seed,flags=opts,ratio=ratio,ref_mse=floor,
                    mse=np.mean((image-ref)**2),l2=np.linalg.norm(image-ref)/np.linalg.norm(ref),
                    bias=np.mean(image-ref),negative_pixels=int((image.min(axis=2)<-1e-6).sum()),
                    minimum=image.min(),ms=times.tolist(),
                    **{k:meta[k] for k in ("cv_pixels","cv_probes","cv_ms","cv_partial")}))
        (folder/"methods.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
        print(ratio,seed,flush=True)
    result=[]
    for dev in ("cpu","gpu"):
        for key in methods:
            group=[r for r in rows if (r["device"],r["method"])==(dev,key)]
            images=np.stack([np.load(folder/f"{dev}-{key}-{seed}.npy") for seed in seeds]).astype(float)
            var=images.var(axis=0,ddof=1).mean()
            assert abs(np.mean((images.mean(axis=0)-ref)**2)+var*(len(seeds)-1)/len(seeds)
                       -np.mean([r["mse"] for r in group]))<1e-10
            info=dict(device=dev,method=key,variance=var,ms=np.median([np.median(r["ms"]) for r in group]),
                      setup=np.median([r["cv_ms"] for r in group]))
            for k in ("cv_pixels","cv_partial","cv_probes","l2","mse","bias","negative_pixels"):
                info[k]=np.mean([r[k] for r in group])
            result.append(info)
            print(ratio,dev,key,*np.round([info["ms"],info["setup"],info["cv_partial"],
                info["l2"],var*1e4,info["negative_pixels"]],5),flush=True)
    (folder/"summary.json").write_text(json.dumps(result,indent=1)+"\n")

if __name__=="__main__":
    for ratio in (.5,.25,.75,0):
        bench(ratio)
