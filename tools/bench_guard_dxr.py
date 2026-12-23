"""DXR setup vs resident dispatch with the same terrain and Mitsuba references."""
import json, subprocess, random
import numpy as np
from bench_embree import base, seeds, root, read_pfm, reference
from bench_embree_large import terrain

tree=base.replace("--guard-cv","--guard-tree")
reduce=tree+" --terminal-nee --prefix-depth 3 --grid-fit --digit-shift"
methods={"brute":base,"tree":tree,"lanes":tree+" --sample-lanes 4",
         "reduce":reduce,"combined":reduce+" --sample-lanes 4"}

def bench(n):
    path=terrain(n)
    folder=root/f"terrain-{n}"
    folder.mkdir(exist_ok=True)
    stamp=folder/"input.rt"
    if stamp.exists() and path.read_bytes()!=stamp.read_bytes():
        raise ValueError("scene changed")
    stamp.write_bytes(path.read_bytes())
    ref,floor=reference(path,folder,1024,batch_triangles=True)
    target=folder/"dxr.pfm"
    def render(flags,seed,timed):
        subprocess.run(["build/rt_dxr",path,target,"8",str(seed),"6",*flags.split(),
            *(["--resident","31","--no-stats"] if timed else [])],check=True,stdout=subprocess.DEVNULL)
        return read_pfm(target).astype(float),json.loads(target.with_suffix(".pfm.json").read_text())
    rows=[]
    for seed in seeds:
        order=list(methods)
        random.Random(seed).shuffle(order)
        images={}
        for k in order:
            image,m=render(methods[k],seed,True)
            images[k]=image
            times=np.array(m["resident_ms"])
            assert times.shape==(31,2) and times.min()>0 and np.isfinite(image).all()
            if k!="brute":
                check,c=render(methods[k],seed,False)
                np.testing.assert_allclose(image,check,atol=1e-6,rtol=1e-5)
            rows.append(dict(method=k,seed=seed,flags=methods[k],ref_mse=floor,
                l2=np.linalg.norm(image-ref)/np.linalg.norm(ref),mse=np.mean((image-ref)**2),
                bounce=c["bounce_rays"] if k!="brute" else None,
                shadow=c["shadow_rays"] if k!="brute" else None,
                **{a:m[a] for a in ("cv_probes","cv_pixels","cv_boxes","cv_prims","cv_tree_bytes","cv_ms",
                    "gpu_as_build_ms","adapter","resident_ms")}))
        np.testing.assert_array_equal(images["brute"],images["tree"])
        (folder/"gpu.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
        print(n,seed,flush=True)
    for k in methods:
        group=[r for r in rows if r["method"]==k]
        print(n,k,np.round([np.median([r["cv_ms"] for r in group]),
            *np.median(np.median([r["resident_ms"] for r in group],axis=1),axis=0),
            np.mean([r["l2"] for r in group])],6),flush=True)

if __name__=="__main__":
    for n in (24,96,224):
        bench(n)
