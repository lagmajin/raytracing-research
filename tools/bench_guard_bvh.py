"""Time guard construction separately from rendering on matching paths."""
import json, random
import numpy as np
from bench_embree import draw, root, engines, seeds, base
from bench_embree_large import terrain

engines["exact"]=("rt_embree","--embree-only --embree-emitters plane --primary-packet 8 --shadow-packet 8 --embree-mode refine".split())

def run(n):
    path=terrain(n)
    folder=root/f"guard-{n}"
    folder.mkdir(exist_ok=True)
    rows=[]
    for seed in seeds:
        order=[(e,f) for e in ("bvh8","exact") for f in (False,True)]
        random.Random(seed).shuffle(order)
        images={}
        for e,fast in order:
            flags=base.replace("--guard-cv","--guard-bvh") if fast else base
            img,m=draw(path,folder,e,flags,seed,8,3)
            images[e,fast]=img
            assert m["cv_bvh"]==fast
            rows.append(dict(engine=e,seed=seed,fast=fast,ms=m["resident_ms"],
                **{k:m[k] for k in ("cv_probes","cv_pixels","cv_boxes","cv_prims","cv_ms","build_ms")}))
        for e in ("bvh8","exact"):
            np.testing.assert_array_equal(images[e,False],images[e,True])
        (folder/"rows.json").write_text(json.dumps(rows,indent=1)+"\n")
    for e,f in sorted(order):
        rs=[r for r in rows if (r["engine"],r["fast"])==(e,f)]
        print(n,e,f,*[np.median([r[k] for r in rs]) for k in ("cv_ms","build_ms","cv_boxes","cv_prims","cv_probes","cv_pixels")],flush=True)

if __name__=="__main__":
    for n in (24,96,224):
        run(n)
