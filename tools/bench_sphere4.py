"""Warm CPU image benchmark. Run from the project root."""
from pathlib import Path
import subprocess,random,json,sys
import numpy as np
from reference import read_scene,mitsuba_scene,read_pfm
import mitsuba as mi

def scenes():
    room=Path("scenes/cornell.rt").read_text()
    empty="\n".join(l for l in room.splitlines() if not l.startswith("sphere "))+"\n"
    grid=empty+"".join(f"sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n"
                       for i in range(30) for j in range(30))
    layers=empty+"".join(f"sphere blue {(x-4)*.21:.6f} {.15+y*.21:.6f} {-.88+.16*z:.6f} .077\n"
                         for z in range(12) for x in range(9) for y in range(7))
    return {"grid":grid,"layers":layers,"room":room}

def run(root,inputs,variants,fields):
    mi.set_variant("scalar_rgb")
    root.mkdir(exist_ok=True,parents=True)
    rows=[]
    for name,text in inputs.items():
        path=root/(name+".rt")
        path.write_text(text)
        model=mitsuba_scene(read_scene(path),mi,5)
        ref=np.array(mi.render(model,spp=1024,seed=3089))
        def frame(seed,flags):
            file=root/"image.pfm"
            subprocess.run(["build/rt_render",path,file,"4",str(seed),"5","--camera-strata",*flags],
                           check=True,stdout=subprocess.DEVNULL)
            return read_pfm(file),json.loads(Path(str(file)+".json").read_text())
        for flags in variants.values(): frame(17,flags)
        for seed in (61,79,107,121,149,181,191,193,197,199):
            baseline,_=frame(seed,["--brute"] if seed==61 else variants["base"])
            order=list(variants)
            random.Random(seed).shuffle(order)
            for method in order:
                img,meta=frame(seed,variants[method])
                delta=np.abs(img-baseline)
                rays=sum(meta[k] for k in ("primary_rays","bounce_rays","shadow_rays"))
                keys=("render_ms","build_ms","box_tests","primitive_tests","bvh_active_bytes",*fields)
                rows.append(dict(scene=name,seed=seed,method=method,rays=rays,
                    err=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),
                    exact_match=bool(np.array_equal(img,baseline)),
                    differing_components=int(np.count_nonzero(delta)),
                    max_abs_diff=float(delta.max(initial=0)),
                    **{k:meta[k] for k in keys}))
        (root/"results.json").write_text(json.dumps(rows,indent=1)+"\n")
        for method in variants:
            g=[x for x in rows if x["scene"]==name and x["method"]==method]
            times=[x["render_ms"] for x in g]
            print(name,method,*np.round([np.median(times),np.percentile(times,95),
                  np.median([x["rays"]/x["render_ms"]/1000 for x in g]),
                  np.median([x["build_ms"] for x in g]),100*np.median([x["err"] for x in g])],4),
                  "image mismatches",sum(not x["exact_match"] for x in g),
                  "max |Δ|",max(x["max_abs_diff"] for x in g),flush=True)

if __name__=="__main__":
    base=["--sah","--avx2","--near-auto"]
    compact=base+["--compact8"]
    variants={"base":base,"compact":compact,"scalar":["--sah","--bvh8","--near-auto","--compact8"]}
    for mode in ("filter","full"):
        for n in (2,3,4):
            variants[mode+str(n)]=compact+["--sphere4",mode,str(n),"--profile-pack"]
    for n in (2,3,4):
        variants["guard"+str(n)]=compact+["--sphere4","guard",str(n),"--profile-pack"]
    run(Path("out/sphere4"),scenes(),variants,
        ("sphere_bytes","sphere_blocks","sphere_packets","sphere_lanes","sphere_candidates","sphere_fallbacks","repack_ms"))
