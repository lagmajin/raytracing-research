"""Single-thread CPU traversal. Measurements come from rt_render's inner steady clock."""
from pathlib import Path
import json,random,subprocess,sys
import numpy as np
import mitsuba as mi
from reference import read_scene,mitsuba_scene,read_pfm
from make_lights import make_scene

mi.set_variant("scalar_rgb")
root=Path("out/bvh8" if "--eight" in sys.argv else "out/bvh15")
root.mkdir(parents=True,exist_ok=True)
room=Path("scenes/cornell.rt").read_text()
grid="\n".join(l for l in room.splitlines() if not l.startswith("sphere "))+"\n"
for i in range(30):
    for j in range(30):
        grid+=f"sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n"
variants={"median":[],"quant":["--quantized-bvh"],"sah":["--sah"],
          "sahQ":["--sah","--quantized-bvh"],"wide":["--wide"],
          "sah4":["--sah","--wide"],"simd":["--simd"],"sah4s":["--sah","--simd"]}
if "--eight" in sys.argv:
    variants={k:variants[k] for k in ("median","sah","sah4s")}
    for split in ("median","sah"):
        for kernel in ("bvh8","avx2"):
            for near in (False,True):
                label=split+"-"+kernel+("-near" if near else "")
                variants[label]=variants[split]+["--"+kernel]+(["--near-first"] if near else [])
if "--compact" in sys.argv:
    if "--eight" not in sys.argv: raise ValueError("--compact needs --eight")
    root=Path("out/compact8-repeat" if "--repeat" in sys.argv else "out/compact8")
    root.mkdir(exist_ok=True)
    variants={}
    for fmt,flags in (("base",[]),("leaf",["--inline-leaves"]),("fp32",["--compact8"])):
        for key,order in (("fixed",[]),("near",["--near-first"]),("auto",["--near-auto"])):
            variants[fmt+"-"+key]=["--sah","--avx2",*flags,*order]
rows=[]
cases=[("room",room),("lights",make_scene(14,"occluded")),("grid",grid)]
if "--layers" in sys.argv:
    if "--eight" not in sys.argv: raise ValueError("--compact needs --eight")
    depth="\n".join(l for l in room.splitlines() if not l.startswith("sphere "))+"\n"
    for z in range(12):
        for x in range(9):
            for y in range(7):
                depth+=f"sphere blue {(x-4)*.21:.6f} {.15+y*.21:.6f} {-.88+.16*z:.6f} .077\n"
    cases=[("layers",depth)]
    root=root/"layers"
    root.mkdir(exist_ok=True)
for name,text in cases:
    path=root/(name+".rt")
    path.write_text(text)
    model=mitsuba_scene(read_scene(path),mi,5)
    ref=np.array(mi.render(model,spp=1024,seed=3089))
    def render(seed,flags):
        out=root/"image.pfm"
        subprocess.run(["build/rt_render",path,out,"4",str(seed),"5","--camera-strata",*flags],
                       stdout=subprocess.DEVNULL,check=True)
        return read_pfm(out),json.loads(Path(str(out)+".json").read_text())
    for seed in ((181,191,193,197,199) if "--repeat" in sys.argv else (61,79,107,121,149)):
        initial,_=render(seed,["--brute"] if seed in (61,181) else [])
        order=list(variants)
        random.Random(seed).shuffle(order)
        for method in order:
            img,s=render(seed,variants[method])
            assert np.array_equal(img,initial),(name,seed,method,abs(img-initial).max())
            rows.append(dict(scene=name,method=method,err=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),
                **{k:s[k] for k in ("seed","build_ms","render_ms","box_tests","primitive_tests",
                                     "node_count","bvh_active_bytes","simd","packed_count","reserved_bytes","avx2","near_first")}))
    (root/"results.json").write_text(json.dumps(rows,indent=1)+"\n")
    for method in variants:
        g=[r for r in rows if r["scene"]==name and r["method"]==method]
        print(name,method,*[float(np.median([r[k] for r in g])) for k in
            ("build_ms","render_ms","box_tests","primitive_tests","node_count","bvh_active_bytes")],
            round(np.mean([r["err"] for r in g])*100,3),flush=True)
