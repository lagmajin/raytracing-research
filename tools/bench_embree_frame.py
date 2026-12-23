"""Do ray-class microbenchmarks translate to full rendering?"""
from bench_embree_plane import compare, root, base, simple, seeds, engines
from bench_ray_stream import inputs
import json
import numpy as np

engines["sah4s"]=("rt_render",["--sah","--simd"])
engines["avx2"]=("rt_render",["--sah","--avx2"])
opts={"camera":" --primary-packet 8","shadow":" --shadow-packet 8",
      "four":" --primary-packet 4 --shadow-packet 4",
      "both":" --primary-packet 8 --shadow-packet 8"}

def bench(name):
    folder=root/("frame-"+name)
    folder.mkdir(exist_ok=True)
    path=folder/"source.rt"
    path.write_text(inputs()[name])
    flags=base if name=="many_lights" else simple
    cases={m:(m,flags,8) for m in ("bvh8","sah4s","avx2","plane")}
    cases.update({k:("plane",flags+v,8) for k,v in opts.items()})
    cases["refinedBoth"]=("refinedPlane",flags+opts["both"],8)
    summary=compare("frame-"+name,path,flags,trials=seeds,repeats=7,
                    ref_spp=2048 if name=="many_lights" else 1024,variants=cases)
    rows=json.loads((folder/"rows.json").read_text())
    lookup={(r["label"],r["seed"]):r for r in rows}
    for rec in summary:
        key=rec["label"]
        rec["vs_plane"]=float(np.median([np.median(lookup["plane",s]["ms"])/
                                    np.median(lookup[key,s]["ms"]) for s in seeds]))
        if key not in opts and key!="refinedBoth":
            continue
        ref="bvh8" if key=="refinedBoth" else "plane"
        def image(k,s):
            return np.load(folder/f"{k}-{s}.npy")
        rec["against_scalar"]=float(max(np.max(abs(image(key,s)-image(ref,s))) for s in seeds))
        if key=="refinedBoth":
            assert rec["against_scalar"]==0, name
        for kind in ("primary","shadow"):
            if kind+"_slots" in lookup[key,seeds[0]]:
                rec[kind+"_fill"]=sum(lookup[key,s][kind] for s in seeds)/sum(lookup[key,s][kind+"_slots"] for s in seeds)
    (folder/"summary.json").write_text(json.dumps(summary,indent=1)+"\n")
    print(name,[(r["label"],round(r["vs_plane"],3),r.get("against_scalar")) for r in summary],flush=True)

if __name__=="__main__":
    for name in ("many_lights","layers","grid","mesh"):
        bench(name)
