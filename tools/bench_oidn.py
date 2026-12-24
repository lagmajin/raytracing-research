"""CPU OIDN color-only comparison against independent Mitsuba references."""
from pathlib import Path
import argparse, json, os, re, statistics, subprocess, time
import numpy as np
from reference import read_scene, mitsuba_scene, read_pfm

ROOT=Path("out/oidn")
OIDN=Path("out/oidn251/oidn-2.5.1.x64.windows/bin")
SIZE=128
SPPS=(4,16,64)
SEEDS=(701,719,733,751)
REF_SEEDS=(8123,9341)
REF_SPP=2048
THREADS=14

def bilateral(a, sigma=.25):
    # Same 5x5 spatial/range kernel used by the mirror filter experiment.
    h,w=a.shape[:2]
    total=np.zeros_like(a,dtype=float)
    norm=np.zeros((h,w,1),dtype=float)
    for dy in range(-2,3):
        for dx in range(-2,3):
            dst=(slice(max(0,-dy),min(h,h-dy)),slice(max(0,-dx),min(w,w-dx)))
            v=np.roll(a,(-dy,-dx),axis=(0,1))[dst]
            weight=np.exp(-.5*(dx*dx+dy*dy+np.sum((v-a[dst])**2,axis=-1,keepdims=True)/sigma**2))
            total[dst]+=v*weight
            norm[dst]+=weight
    return total/norm

def prepare(name):
    source=Path("scenes")/(name+".rt")
    text=source.read_text(encoding="utf-8")
    text=re.sub(r"(?m)^size\s+\d+\s+\d+",f"size {SIZE} {SIZE}",text,count=1)
    if name=="rough":
        text=text.replace("ggxauto ","ggx ")
    folder=ROOT/name
    folder.mkdir(parents=True,exist_ok=True)
    scene=folder/"scene.rt"
    if scene.exists() and scene.read_text(encoding="utf-8")!=text:
        raise ValueError("Scene changed; choose a new output directory")
    scene.write_text(text,encoding="utf-8")
    return scene,folder

def references(scene,folder):
    import mitsuba as mi
    mi.set_variant("scalar_rgb")
    images=[]
    model=None
    for seed in REF_SEEDS:
        path=folder/f"ref-{REF_SPP}-{seed}.npy"
        if not path.exists():
            if model is None: model=mitsuba_scene(read_scene(scene),mi,6)
            np.save(path,np.array(mi.render(model,seed=seed,spp=REF_SPP)))
            print("reference",scene.parent.name,seed,flush=True)
        images.append(np.load(path).astype(float))
    return images

def quality(image,a,b,edge):
    ref=(a+b)*.5
    corrected=(image-a)*(image-b)
    return dict(mse=float(np.mean((image-ref)**2)),
                corrected_mse=float(np.mean(corrected)),
                edge_corrected_mse=float(np.mean(corrected[edge])),
                bias_rgb=np.mean(image-ref,axis=(0,1)).tolist())

def run(name,refs_only=False):
    scene,folder=prepare(name)
    a,b=references(scene,folder)
    if refs_only: return
    ref=(a+b)*.5
    gradient=np.zeros(ref.shape[:2])
    gradient[1:]+=np.sum((ref[1:]-ref[:-1])**2,axis=2)
    gradient[:,1:]+=np.sum((ref[:,1:]-ref[:,:-1])**2,axis=2)
    edge=gradient>=np.quantile(gradient,.9)
    floor=float(np.mean((a-b)**2)/4)
    env=os.environ.copy()
    env["PATH"]=str(OIDN.resolve())+os.pathsep+env.get("PATH","")
    env["OIDN_NUM_THREADS"]=str(THREADS)
    env["OIDN_SET_AFFINITY"]="0"
    rows=[]
    for spp in SPPS:
        for seed in SEEDS:
            image=folder/f"{spp}-{seed}.pfm"
            cmd=["build/rt_render.exe",str(scene),str(image),str(spp),str(seed),"6",
                 "--camera-sobol","--path-sobol","--light-sampling","power",
                 "--sah","--avx2","--compact8","--near-auto","--resident","3"]
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            meta=json.loads(Path(str(image)+".json").read_text())
            raw=read_pfm(image)
            inp,out=folder/"color.raw",folder/"denoised.raw"
            raw.astype("<f4").tofile(inp)
            t=time.perf_counter()
            data=json.loads(subprocess.check_output(
                ["out/oidn_probe.exe",str(inp),str(out),str(SIZE),str(SIZE),str(THREADS),"3"],
                env=env,text=True))
            wall=(time.perf_counter()-t)*1000
            den=np.fromfile(out,dtype="<f4").reshape(raw.shape).astype(float)
            t=time.perf_counter()
            filt=bilateral(raw)
            filter_ms=(time.perf_counter()-t)*1000
            if not all(np.isfinite(x).all() for x in (raw,den,filt)):
                raise AssertionError("nonfinite image")
            row=dict(scene=name,spp=spp,seed=seed,render_ms=statistics.median(meta["resident_ms"]),
                     render_samples_ms=meta["resident_ms"],oidn=data,oidn_process_wall_ms=wall,
                     bilateral_ms=filter_ms,reference_floor=floor,
                     quality={k:quality(v,a,b,edge) for k,v in
                              (("raw",raw),("bilateral",filt),("oidn",den))})
            rows.append(row)
        print(name,spp,[(method,round(statistics.median(
            r["quality"][method]["corrected_mse"] for r in rows if r["spp"]==spp),7))
            for method in ("raw","bilateral","oidn")],flush=True)
    (folder/"results.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf-8")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--refs-only",action="store_true")
    p.add_argument("--scene",choices=("cornell","many_lights","rough"))
    args=p.parse_args()
    for name in ((args.scene,) if args.scene else ("cornell","many_lights","rough")):
        run(name,args.refs_only)
