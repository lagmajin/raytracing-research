"""Camera strata and lighting-aware sampling. Run --refs first."""
from pathlib import Path
import sys, json, random, subprocess, time
import numpy as np
import mitsuba as mi
from reference import read_scene, mitsuba_scene, read_pfm, write_pfm
mi.set_variant("scalar_rgb")
root=Path("out/lighting")
root.mkdir(parents=True,exist_ok=True)
cases={"broad":(.18,-.45,.9),"side":(.42,.51,.32),"small":(.17,-.8,.24),
       "rough":(.65,-.7,.55),"cornell":None,"wire":None}
def make(name,mode):
    case=cases[name]
    s=Path("scenes/"+("ggx1" if case else "cornell")+".rt").read_text()
    if case:
        a,x,w=case
        s="\n".join((line.replace("ggx1","ggx"+mode)+f" {a}" if "ggx1" in line else
            f"quad lamp {x} 1.98 -0.325  {w} 0 0  0 0 {w}" if line.startswith("quad lamp") else
            "material lamp light "+(" ".join([str(12*(.65/w)**2)]*3)) if line.startswith("material lamp") else line)
            for line in s.splitlines())
    if name=="wire":
        s+="\nquad red -0.02 0.04 0.81  0.017 0 0  0.28 1.78 0\n"
    path=root/f"{name}{mode.replace(':','-')}.rt"
    path.write_text(s+"\n")
    return path

if "--refs" in sys.argv:
    for name in cases:
        sc=mitsuba_scene(read_scene(make(name,"")),mi,8)
        for seed in [321,654]:
            write_pfm(root/f"{name}-{seed}.pfm",np.array(mi.render(sc,spp=2048,seed=seed)))
        print(name,flush=True)
    sys.exit()

cpu="--cpu" in sys.argv
matched="--matched" in sys.argv
baseline="--baseline" in sys.argv
camera="--camera" in sys.argv or baseline or matched
tag=("cpu" if cpu else "gpu")+("-baseline" if baseline else "-camera" if camera else "-light")
exe="rt_render" if cpu else "rt_dxr"
if matched: tag="matched"
rows=[]
rng=random.Random(462)
names=["cornell","wire","small"] if camera else list(cases)[:4]
for name in names:
    refs=[read_pfm(root/f"{name}-{s}.pfm").astype(float) for s in [321,654]]
    ref=sum(refs)/2
    # Exclude emitter peaks when computing the gradient mask.
    dy,dx=np.gradient(np.clip(ref,0,1).mean(2))
    grad=np.hypot(dx,dy)
    edge=grad>=np.quantile(grad,.9)
    for spp in ([16] if matched else [4,16,64] if camera else [32]):
        opts=["iid","pair","strata"] if camera else ["",":pick",":lit"]
        if baseline:
            opts=["legacy","legacy-pair"] if cpu else ["legacy"]
        if matched:
            opts=["legacy","iid","strata"]
        for seed in (range(211,216) if matched else range(61,64) if camera else range(81,86)):
            for option in rng.sample(opts,len(opts)):
                mode=(":lit" if name=="small" else "") if camera else option
                flags=["--camera-"+option] if camera else ["--camera-iid"]
                if matched:
                    spp=16 if option=="strata" else 64
                    if option=="legacy": flags=[]
                if baseline:
                    flags=["--antithetic-camera"] if option=="legacy-pair" else []
                out=root/(tag+".pfm")
                cmd=["build/"+exe,make(name,mode),out,str(spp),str(seed),"8",*flags]
                start=time.perf_counter()
                subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
                wall=(time.perf_counter()-start)*1000
                meta=json.loads(Path(str(out)+".json").read_text())
                img=read_pfm(out).astype(float)
                assert np.isfinite(img).all() and img.min()>=0
                d=(img-ref)**2
                rows.append(dict(scene=name,spp=spp,seed=seed,option=option or "cos",
                    wall_ms=wall,ms=meta["render_ms" if cpu else "gpu_dispatch_ms"],
                    full=np.sqrt(d.mean()/np.mean(ref**2)),
                    edge=np.sqrt(d[edge].mean()/np.mean(ref[edge]**2)),
                    cross_mse=np.mean((img-refs[0])*(img-refs[1]))))
        if not matched: print(name,spp,[(o,round(np.mean([x["full"] for x in rows if x["scene"]==name and x["spp"]==spp and x["option"]==(o or "cos")]),5)) for o in opts],flush=True)
        (root/f"{tag}.json").write_text(json.dumps(rows,indent=2)+"\n")
