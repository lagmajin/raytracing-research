"""Compare GGX direction proposals with fixed shading and depth."""
import json
import random
import subprocess
import sys
from pathlib import Path
import numpy as np
import mitsuba as mi
from reference import read_scene, mitsuba_scene, read_pfm, write_pfm

mi.set_variant("scalar_rgb")
root = Path("out/proposals")
root.mkdir(parents=True, exist_ok=True)
base = Path("scenes/ggx1.rt").read_text()
alphas = [.125, .25, .53, .875, .183, .40, .71]
def scene(a, kind):
    path = root/f"{kind.replace(':','-')}-{a}.rt"
    path.write_text("\n".join(s.replace("ggx1", kind)+f" {a}" if "ggx1" in s else s
                              for s in base.splitlines())+"\n")
    return path

if "--refs" in sys.argv:
    for a in alphas:
        ref = np.array(mi.render(mitsuba_scene(read_scene(scene(a,"ggx")),mi,8),spp=2048,seed=213))
        write_pfm(root/f"ref-{a}.pfm",ref)
        print(a,flush=True)
    sys.exit()

roi = np.s_[34:52,17:48]
rng = random.Random(234)
rows = []
holdout = "--holdout" in sys.argv
cpu = "--cpu" in sys.argv
tag = "cpu" if cpu else "test" if holdout else "train"
exe = "rt_render" if cpu else "rt_dxr"
for a in (alphas[:1] if cpu else alphas[4:] if holdout else alphas[:4]):
    ref = read_pfm(root/f"ref-{a}.pfm")
    for model in (["ggx"] if cpu else ["ggx","ggxauto"]):
        options = ["",":v",":mix"]
        pick = ":v" if a<.19 else ":mix" if a<(.39 if model=="ggxauto" else .60) else ""
        if holdout:
            options[options.index(pick)] = ":pick"
        images = {p:[] for p in options}
        times = {p:[] for p in options}
        for seed in (range(191,196) if holdout else range(121,124 if cpu else 128)):
            for p in rng.sample(options,len(options)):
                out = root/f"{tag}.pfm"
                subprocess.run(["build/"+exe,scene(a,model+p),out,"64",str(seed),"8"],
                               check=True,stdout=subprocess.DEVNULL)
                img=read_pfm(out).astype(float)
                assert np.isfinite(img).all() and img.min()>=0
                if holdout and p==":pick" and seed==191:
                    check=root/"check.pfm"
                    subprocess.run(["build/"+exe,scene(a,model+pick),check,"64",str(seed),"8"],
                                   check=True,stdout=subprocess.DEVNULL)
                    assert np.array_equal(img,read_pfm(check))
                images[p].append(img)
                if not cpu:
                    times[p].append(json.loads(Path(str(out)+".json").read_text())["gpu_dispatch_ms"])
        for p in options:
            stack=np.stack(images[p])
            mean=stack.mean(0)
            variance=stack.var(0,ddof=1)
            ms=None if cpu else float(np.median(times[p]))
            row=dict(alpha=a,model=model,proposal=(pick if p==":pick" else p) or "cos", selected=p==":pick",times=times[p],ms=ms,
                     variance=float(variance[roi].mean()), full_variance=float(variance.mean()),
                     roi_mean=float(mean[roi].mean()), mse=float(((stack-ref)**2).mean()) if model=="ggx" else None,
                     roi_mse=float(((stack-ref)[:,34:52,17:48]**2).mean()) if model=="ggx" else None)
            if model=="ggx":
                assert np.linalg.norm(mean-ref)/np.linalg.norm(ref)<.12
            rows.append(row)
            print(a,model,p,ms,row["variance"],row["roi_mse"],flush=True)
        (root/f"{tag}.json").write_text(json.dumps(rows,indent=2)+"\n")
