"""Ablation of direction numbers, light selection and specialized shader."""
from pathlib import Path
import json, random, subprocess, sys
import numpy as np
import mitsuba as mi
from make_lights import make_scene
from reference import read_scene,mitsuba_scene,read_pfm,write_pfm
mi.set_variant("scalar_rgb")
root=Path("out/transport")
root.mkdir(exist_ok=True,parents=True)
cases={"few":(2,"graded"),"many":(10,"graded"),"flat":(10,"uniform"),"hidden":(10,"occluded")}
held="--held" in sys.argv
if held:
    cases={"medium":(6,"graded"),"large":(16,"graded"),"blocked":(16,"occluded")}
for name,(side,pattern) in cases.items():
    path=root/f"{name}.rt"
    path.write_text(make_scene(side,pattern))
    if "--refs" in sys.argv:
        scene=mitsuba_scene(read_scene(path),mi,6)
        for seed in (632,914):
            write_pfm(root/f"{name}{seed}.pfm",np.array(mi.render(scene,spp=2048,seed=seed)))
        print(name,flush=True)
if "--refs" in sys.argv:
    sys.exit()

def measure(name,seed,method="uniform",sobol=False,special=False,cpu=False,spp=16):
    path=root/f"{name}.rt"
    out=root/("cpu.pfm" if cpu else "gpu.pfm")
    args=["build/rt_render" if cpu else "build/rt_dxr",path,out,str(spp),str(seed),"6","--camera-sobol"]
    if not cpu: args+=["--no-stats","--resident","19"]
    if method!="uniform": args+=["--light-sampling",method]
    if sobol: args.append("--path-sobol")
    if special: args.append("--specialize")
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
    stats=json.loads(Path(str(out)+".json").read_text())
    img=read_pfm(out)
    a,b=[read_pfm(root/f"{name}{s}.pfm") for s in (632,914)]
    ref=(a+b)/2
    assert np.isfinite(img).all() and img.min()>=0
    row=dict(scene=name,spp=spp,seed=seed,method=method,path=sobol,special=special,cpu=cpu,
             error=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),
             mse=float(np.mean((img-a)*(img-b))),mean=float(img.mean()),ref_mean=float(ref.mean()))
    if cpu:
        row["ms"]=stats["render_ms"]
    else:
        t=np.asarray(stats["resident_ms"])
        row.update(ms=float(np.median(t[:,0])),wall=float(np.median(t[:,1])),samples=t.tolist())
    for key in ("pso_ms","light_tree_ms","light_tree_bytes","specialized","shader_bytes"):
        if key in stats: row[key]=stats[key]
    return row,img

if "--pilot" in sys.argv:
    rows=[]
    for name in cases:
        for s in (343,453,563):
            for multi in [False,True]:
                r,_=measure(name,s,sobol=multi)
                rows.append(r)
        print(name,[(multi,round(np.mean([r["error"] for r in rows if r["scene"]==name and r["path"]==multi]),4)) for multi in [False,True]],flush=True)
    (root/"pilot.json").write_text(json.dumps(rows,indent=2)+"\n")
    sys.exit()

if "--target" in sys.argv:
    assert held
    rows=[]
    opts=[(m,n) for m in ("uniform","power","spatial","tree") for n in (8,16,32)]
    for seed in (1501,1502,1503):
        random.Random(seed).shuffle(opts)
        for m,n in opts:
            r,_=measure("large",seed,m,True,m=="tree",spp=n)
            rows.append(r)
        (root/"target.json").write_text(json.dumps(rows,indent=2)+"\n")
    sys.exit()

cpu="--cpu" in sys.argv
tag="held" if held else "cpu" if cpu else "gpu"
rng=random.Random(917)
rows=[]
for name in cases:
    for seed in ((838,949,1060) if held else (505,616) if cpu else (505,616,727)):
        options=[(mode,multi,False) for mode in ("uniform","tree","power","spatial") for multi in (False,True)]
        if not cpu:
            options += [(m,q,True) for m in ("tree","uniform") for q in (False,True)]
        if held:
            options=[(m,True,False) for m in ("uniform","power","spatial","tree")]+[("tree",True,True)]
        rng.shuffle(options)
        images={}
        for mode,multi,fast in options:
            row,img=measure(name,seed,mode,multi,fast,cpu)
            if not cpu: assert row["specialized"]==fast
            rows.append(row)
            images[mode,multi,fast]=img
        for r in rows[-len(options):]:
            if r["special"]:
                x,y=[images[r["method"],r["path"],flag] for flag in (True,False)]
                r["delta_max"]=float(abs(x-y).max())
                r["delta_rel"]=float(np.linalg.norm(x-y)/np.linalg.norm(y))
                print(name,seed,r["method"],r["path"],r["delta_max"],r["delta_rel"],flush=True)
        print(name,seed,tag,flush=True)
        (root/f"{tag}.json").write_text(json.dumps(rows,indent=2)+"\n")
