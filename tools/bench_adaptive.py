"""Run from repository root after building rt_dxr."""
from pathlib import Path
import json, random, subprocess, sys
import numpy as np
import mitsuba as mi
from make_lights import make_scene
from reference import read_scene,mitsuba_scene,read_pfm,write_pfm

mi.set_variant("scalar_rgb")
root=Path("out/adaptive")
root.mkdir(exist_ok=True,parents=True)
cases=dict(tiny=(2,"graded"), mid=(8,"graded"), dense=(14,"graded"), walls=(14,"occluded"), smallwalls=(3,"occluded"), fewwalls=(2,"occluded"), tall=(12,"occluded"))
for name,(side,pattern) in cases.items():
    path=root/f"{name}.rt"
    path.write_text(make_scene(side,pattern))
    if name=="tall":
        path.write_text(path.read_text().replace("0 2.15 0","0 2.97 0"))
    if "--refs" in sys.argv:
        scene=mitsuba_scene(read_scene(path),mi,6)
        for seed in (632,914):
            write_pfm(root/f"{name}{seed}.pfm",np.array(mi.render(scene,spp=2048,seed=seed)))
        print(name,flush=True)
if "--refs" in sys.argv:
    sys.exit()

def measure(name,seed,method,mode,spp,baseline=None):
    out=root/"result.pfm"
    count=41 if baseline else 19
    pair=["--paired-transport",baseline] if baseline else []
    subprocess.run(["build/rt_dxr",root/f"{name}.rt",out,str(spp),str(seed),"6",
        "--no-stats","--resident",str(count),*pair,"--specialize","--camera-sobol",
        "--light-sampling",method,"--path-mode",mode],check=True,stdout=subprocess.DEVNULL)
    stats=json.loads(Path(str(out)+".json").read_text())
    assert stats["specialized"] and len(stats["resident_ms"])==count
    if baseline:
        assert len(stats["baseline_ms"])==count and stats["paired_transport"]==baseline
    img=read_pfm(out)
    assert np.isfinite(img).all() and img.min()>=0
    a,b=[read_pfm(root/f"{name}{s}.pfm") for s in (632,914)]
    ref=(a+b)/2
    ms=float(np.median(np.asarray(stats["resident_ms"])[:,0]))
    row=dict(scene=name,seed=seed,spp=spp,method=method,mode=mode,ms=ms,
             error=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),
             bias=float(img.mean()/ref.mean()-1))
    for k in ("light_sampling","path_mode","light_tree_ms","policy_us","resident_ms"):
        row[k]=stats[k]
    if baseline:
        row.update(baseline=baseline,baseline_ms=stats["baseline_ms"])
    return row,img

def run(tag,scenes,configs,seeds):
    rows=[]
    for name in scenes:
        for seed in seeds:
            options=list(configs)
            random.Random(seed).shuffle(options)
            images={}
            for method,mode,spp in options:
                r,img=measure(name,seed,method,mode,spp)
                key=(r["light_sampling"],r["path_mode"],spp)
                if key in images:
                    assert np.array_equal(images[key],img),key
                images[key]=img
                rows.append(r)
        print(tag,name,flush=True)
        (root/f"{tag}.json").write_text(json.dumps(rows,indent=1)+"\n")

if "--pilot" in sys.argv:
    run("pilot",["tiny","mid","walls"],[(m,q,16) for m in ("tree","visibility","power","spatial")
        for q in ("off","select","light","first","full")],(1711,1811))
elif "--test" in sys.argv:
    run("test",["fewwalls","smallwalls","dense","tall"],
        [(m,q,16) for m,q in [("auto","auto"),("auto-visible","auto"),("power","select"),
            ("power","first"),("tree","light"),("tree","full"),("visibility","light"),
            ("spatial","first"),("auto","off"),("auto","full")]],(1931,2027,2141))
elif "--cpu" in sys.argv:
    rows=[]
    for name in ("fewwalls","smallwalls","dense","tall"):
        ref=sum(read_pfm(root/f"{name}{s}.pfm") for s in (632,914))/2
        for seed in (1931,2027,2141):
            out=root/"cpu.pfm"
            subprocess.run(["build/rt_render",root/f"{name}.rt",out,"16",str(seed),"6",
                "--camera-sobol","--path-sobol","--light-sampling","tree"],check=True,stdout=subprocess.DEVNULL)
            img=read_pfm(out)
            stats=json.loads(Path(str(out)+".json").read_text())
            rows.append(dict(scene=name,seed=seed,method="tree",mode="full",spp=16,ms=stats["render_ms"],
                error=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),bias=float(img.mean()/ref.mean()-1)))
    (root/"cpu.json").write_text(json.dumps(rows,indent=1)+"\n")
elif "--uniform" in sys.argv:
    run("uniform",["fewwalls","smallwalls","dense","tall"],[("uniform","auto",16)],(1931,2027,2141))
elif "--pairs" in sys.argv:
    rows=[]
    tests=[(name,seed,b) for name in ("fewwalls","smallwalls","dense","tall")
           for seed in (1931,2027,2141) for b in ("full","uniform","tree")
           if b!="tree" or cases[name][0]>8]
    random.Random(810).shuffle(tests)
    original=json.loads((root/"test.json").read_text())
    for name,seed,b in tests:
        method="auto-visible" if b=="tree" else "auto"
        r,_=measure(name,seed,method,"auto",16,b)
        assert any(all(r[k]==t[k] for k in ("scene","seed","method","mode","error")) for t in original)
        rows.append(r)
        (root/"pairs.json").write_text(json.dumps(rows,indent=1)+"\n")
elif "--refs" not in sys.argv:
    raise SystemExit("choose --refs, --pilot, --test, --uniform, --cpu or --pairs")
