"""Resident worker scaling. Compare identical seeds, across worker counts, within each engine."""
from pathlib import Path
import json, random
import numpy as np
from bench_embree import draw, root, base, engines, seeds, reference
from bench_embree_large import terrain

counts=(1,2,4,8,12,16,24)
engines["pad"]=("rt_embree",("--embree-only --embree-mode refine --embree-emitters plane "
    "--primary-packet 8 --shadow-packet 8 --embree-pad 0.000001").split())

def bench(n,size):
    folder=root/f"workers-{n}-{size}"
    folder.mkdir(exist_ok=True)
    source=terrain(n) if n else Path("scenes/many_lights.rt")
    text=source.read_text().replace("size 64 64",f"size {size} {size}")
    path=folder/"input.rt"
    if path.exists() and path.read_text()!=text:
        raise ValueError("scene changed")
    path.write_text(text)
    ref,floor=reference(path,folder,1024,batch_triangles=bool(n))
    rows=[]
    for seed in seeds:
        order=[(engine,t) for t in counts for engine in ("bvh8","pad")]
        random.Random(seed).shuffle(order)
        checks={}
        for engine,t in order:
            flags=base.replace("--guard-cv","--guard-bvh")+f" --grid-fit --terminal-nee --digit-shift --prefix-depth 3 --workers {t}"
            img,m=draw(path,folder,engine,flags,seed,8,13)
            assert m["workers"]==t
            counters={k:m[k] for k in ("primary_rays","bounce_rays","shadow_rays","primitive_tests","box_tests")}
            if engine in checks:
                np.testing.assert_array_equal(checks[engine][0],img)
                assert checks[engine][1]==counters
            else:
                checks[engine]=(img,counters)
            rows.append(dict(seed=seed,engine=engine,workers=t,flags=flags,ms=m["resident_ms"],
                ref_mse=floor,l2=np.linalg.norm(img-ref)/np.linalg.norm(ref),mse=np.mean((img-ref)**2),
                pool_ms=m["worker_setup_ms"],build_ms=m["build_ms"],**counters))
        delta=np.max(np.abs(checks["bvh8"][0]-checks["pad"][0]))
        for r in rows[-len(order):]:
            r["across_engines"]=delta
        (folder/"workers.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
        print(n,size,seed,delta,flush=True)
    report(rows)

def report(rows):
    def times(k,t):
        return np.array([np.median(r["ms"]) for r in rows if r["workers"]==t and r["engine"]==k])
    for t in counts:
        cpu,emb=times("bvh8",t),times("pad",t)
        print(t,*np.round([np.median(cpu),np.median(emb),np.median(times("bvh8",1)/cpu),
              np.median(times("pad",1)/emb),np.median(cpu/emb),
              np.median([r["pool_ms"] for r in rows if r["workers"]==t])],4),flush=True)

if __name__=="__main__":
    bench(224,64)
    bench(0,64)
    bench(224,128)
