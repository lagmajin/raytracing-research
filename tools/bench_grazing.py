"""Check near-tangent sphere remedies against identical FP64 paths."""
import json, subprocess
import numpy as np
from bench_embree import root, build, compare, engines, seeds, base, simple
from bench_embree_large import terrain
from bench_ray_stream import inputs

def bench(name):
    folder=root/("graze-"+name)
    folder.mkdir(exist_ok=True)
    if name=="terrain":
        path=terrain(224)
        for mode in ("audit","audit-robust","audit-hybrid","audit-pad"):
            subprocess.run([build/"rt_ray_stream",path,folder/(mode+".json"),"12511","16","1","grid",mode],check=True)
    else:
        path=folder/"source.rt"
        path.write_text(inputs()[name])
    flags=(base.replace("--guard-cv","--guard-bvh")+" --grid-fit" if name!="grid" else simple)
    flags+=" --terminal-nee --prefix-depth 3 --digit-shift"
    cases={"bvh8":("bvh8",flags,16)}
    for key,more in {"refine":"","robust":"--embree-robust","pad":"--embree-pad 0.000001",
                     "hybrid":"--embree-sphere-bvh"}.items():
        engines[key]=("rt_embree",("--embree-only --embree-mode refine --embree-emitters plane "
                      "--primary-packet 8 --shadow-packet 8 "+more).split())
        cases[key]=(key,flags,16)
    compare(folder.name,path,flags,trials=seeds,repeats=7,ref_spp=1024,variants=cases,
            batch_triangles=name=="terrain")
    rows=json.loads((folder/"rows.json").read_text())
    for k in cases:
        rs=[r for r in rows if r["label"]==k]
        print(name,k,sum(r["fallbacks"] or 0 for r in rs),sum(r["changed_pixels"] for r in rs),flush=True)

if __name__=="__main__":
    for scene in ("terrain","grid","many_lights"):
        bench(scene)
