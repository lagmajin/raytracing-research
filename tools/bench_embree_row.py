"""Cross-pixel shadow queues vs per-pixel packets, with paired seeds."""
from pathlib import Path
import json, random
import numpy as np
from bench_embree import root, base, engines, seeds, draw, reference
from bench_embree_large import terrain

def bench(n):
    path=terrain(n) if n else Path("scenes/many_lights.rt")
    folder=root/(f"terrain-{n}" if n else "many_lights")
    folder.mkdir(exist_ok=True)
    stamp=folder/"input.rt"
    if stamp.exists() and stamp.read_bytes()!=path.read_bytes():
        raise ValueError("scene changed")
    stamp.write_bytes(path.read_bytes())
    ref,floor=reference(path,folder,1024 if n else 2048,batch_triangles=bool(n))
    engines["exact"]=("rt_embree","--embree-only --embree-mode refine --embree-emitters plane".split())
    guard=base.replace("--guard-cv","--guard-bvh")
    rows=[]
    for count in (2,8,16):
        for seed in seeds:
            methods={}
            for cut in (False,True):
                flags=guard+(" --prefix-depth 3 --terminal-nee --grid-fit --digit-shift" if cut else "")
                for mode,extra in (("bvh8",""),("pixel"," --shadow-packet 8"),("row"," --shadow-packet 8 --shadow-row")):
                    if mode!="bvh8" and count>=8:
                        extra+=" --primary-packet 8"
                    methods[cut,mode]=flags+extra
            order=list(methods)
            random.Random(seed+count).shuffle(order)
            images={}
            block=[]
            for cut,mode in order:
                flags=methods[cut,mode]
                img,m=draw(path,folder,"bvh8" if mode=="bvh8" else "exact",flags,seed,count,7)
                images[cut,mode]=img
                block.append(dict(mode=mode,cut=cut,seed=seed,spp=count,flags=flags,
                    ref_mse=floor,l2=np.linalg.norm(img-ref)/np.linalg.norm(ref),mse=np.mean((img-ref)**2),
                    bias=np.mean(img-ref),ms=m["resident_ms"],shadow=m["shadow_rays"],bounce=m["bounce_rays"],
                    packets=m.get("shadow_packets",0)))
            for r in block:
                cut=r["cut"]
                r["delta"]=float(np.max(abs(images[cut,r["mode"]]-images[cut,"bvh8"])))
                if r["mode"]=="row":
                    pixel=next(b for b in block if b["cut"]==cut and b["mode"]=="pixel")
                    assert r["shadow"]==pixel["shadow"] and r["bounce"]==pixel["bounce"]
                    assert r["packets"]<=pixel["packets"]
                    np.testing.assert_array_equal(images[cut,"pixel"],images[cut,"row"])
            rows.extend(block)
            (folder/"rowsweep.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
            print(n,count,seed,flush=True)
        report(rows,count)

def report(rows,count):
    for cut in (False,True):
        for mode in ("bvh8","pixel","row"):
            group=[r for r in rows if (r["spp"],r["cut"],r["mode"])==(count,cut,mode)]
            t=np.median([r["ms"] for r in group],axis=1)
            err=np.mean([r["mse"] for r in group])
            packets=sum(r["packets"] for r in group)
            fill=sum(r["shadow"] for r in group)/(8*packets) if packets else 0
            if mode=="pixel":
                pixel=t
            print(count,cut,mode,*np.round([np.median(t),fill,err*1e4,np.mean([r["l2"] for r in group]),
                  np.median(pixel/t) if mode=="row" else 1,max(r["delta"] for r in group)],6),flush=True)

if __name__=="__main__":
    for n in (0,224):
        bench(n)
