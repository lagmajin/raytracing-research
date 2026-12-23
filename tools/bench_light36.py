"""36-light estimator comparisons. From repository root, with Mitsuba installed."""
from pathlib import Path
import json,random,subprocess,sys
import numpy as np
from reference import read_scene,mitsuba_scene,read_pfm
import mitsuba as mi

root=Path("out/light36")
root.mkdir(exist_ok=True,parents=True)
scene=Path("scenes/many_lights.rt")
cpu_flags="--sah --avx2 --compact8 --near-auto --cache-faces --sphere4 full 3 --reciprocal".split()
uniform="--camera-strata"
power=uniform+" --light-sampling power"
qmc="--camera-sobol --path-sobol --light-sampling power"
rr=" --rr-depth 2"
shadow=" --shadow-roulette 0.03"
screen={"uniform":uniform,"power":power,"sobol":qmc,
        "tree":qmc.replace("power","tree"),"spatial":qmc.replace("power","spatial"),
        "path":qmc+rr,"shadow":qmc+shadow,"joint":qmc+rr+shadow,
        "mild":qmc+" --rr-depth 3 --shadow-roulette 0.01"}

def reference(path,folder,ref_spp=4096,batch_triangles=False):
    mi.set_variant("scalar_rgb")
    model=mitsuba_scene(read_scene(path),mi,6,batch_triangles=batch_triangles)
    refs=[]
    for seed in (632,914):
        file=folder/(f"mi-{seed}.npy" if ref_spp==4096 else f"mi-{ref_spp}-{seed}.npy")
        if not file.exists():
            np.save(file,np.array(mi.render(model,seed=seed,spp=ref_spp)))
        refs.append(np.load(file).astype(float))
    return np.mean(refs,0),float(np.mean((refs[0]-refs[1])**2)/4)

def run(tag,methods,seeds,devices=("cpu","gpu"),spp=16,path=scene,folder=root,ref_spp=4096):
    folder.mkdir(exist_ok=True,parents=True)
    stamp=folder/"input.rt"
    if stamp.exists() and stamp.read_bytes()!=path.read_bytes():
        raise ValueError("Input changed. Select a new output folder.")
    stamp.write_bytes(path.read_bytes())
    ref,floor=reference(path,folder,ref_spp)
    rows=[]
    file=folder/(tag+".pfm")
    def render(device,flags,seed,counts=False):
        cmd=["build/rt_render" if device=="cpu" else "build/rt_dxr",path,file,str(spp),str(seed),"6"]
        if device=="cpu": cmd+=cpu_flags+["--resident","5"]
        elif not counts: cmd+=["--resident","21","--no-stats"]
        subprocess.run([*cmd,*flags.split()],check=True,stdout=subprocess.DEVNULL)
        return read_pfm(file),json.loads(Path(str(file)+".json").read_text())
    samples_per_method=spp if isinstance(spp,dict) else dict.fromkeys(methods,spp)
    for seed in seeds:
        order=list(methods)
        random.Random(seed).shuffle(order)
        for device in devices:
            for name in order:
                flags=methods[name]
                spp=samples_per_method[name]
                img,m=render(device,flags,seed)
                samples=np.array(m["resident_ms"])
                if device=="gpu":
                    samples=samples[:,0]
                    check,c=render(device,flags,seed,True)
                    np.testing.assert_allclose(img,check,atol=1e-6,rtol=1e-5)
                else: c=m
                assert np.all(samples>0) and np.isfinite(img).all()
                diff=img-ref
                row=dict(seed=seed,ref_spp=ref_spp,method=name,device=device,spp=spp,flags=flags,
                         ms=samples.tolist(),setup=m["build_ms" if device=="cpu" else "light_tree_ms"],
                         cv_probes=m.get("cv_probes",0),cv_ms=m.get("cv_ms",0),cv_pixels=m.get("cv_pixels",0),cv_bytes=m.get("cv_bytes",0),
                         negative=int((img.min(axis=2)<-1e-6).sum()),minimum=float(img.min()),
                         grid_bytes=m.get("emitter_grid_bytes",0),bounce=c["bounce_rays"],shadow=c["shadow_rays"],
                         mse=float(np.mean(diff**2)),floor=floor,mean=float(diff.mean()),
                         l2=float(np.linalg.norm(diff)/np.linalg.norm(ref)),p99=float(np.percentile(abs(diff),99)))
                rows.append(row)
                np.save(folder/f"{tag}-{device}-{name}-{seed}.npy",img)
            print(tag,seed,device,flush=True)
            (folder/(tag+".json")).write_text(json.dumps(rows,indent=1)+"\n")
    report(rows)

def report(rows):
    for device in sorted(set(r["device"] for r in rows)):
        for name in sorted(set(r["method"] for r in rows)):
            g=[r for r in rows if r["device"]==device and r["method"]==name]
            if not g: continue
            t=np.median([np.median(r["ms"]) for r in g])
            print(device,name,*np.round([t,100*np.mean([r["l2"] for r in g]),
                *[np.mean([r[k] for r in g]) for k in ("bounce","shadow")],
                1e4*t*np.mean([r["mse"] for r in g])],4),flush=True)

if __name__=="__main__":
    run("screen",screen,(71,153,281,409))
