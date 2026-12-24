"""Compare complete paths with identical camera streams. Timers are in-process."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_light36 import cpu_flags, reference, read_pfm

root = Path("out/embree")
root.mkdir(parents=True, exist_ok=True)
build = Path("build-embree")
base = "--camera-sobol --path-sobol --light-sampling grid --guard-cv"
combined = base+" --terminal-nee --prefix-depth 3 --grid-fit --digit-shift --clear-segments"
simple = "--camera-sobol --path-sobol --light-sampling power"
seeds = (12101,12203,12301,12409,12511,12613,12721,12809)
engines = {
    "bvh8": ("rt_render",cpu_flags),
    "off": ("rt_embree",["--embree-mode","off",*cpu_flags]),
    "native": ("rt_embree",[]),
    "robust": ("rt_embree",["--embree-robust"]),
    "refine": ("rt_embree",["--embree-mode","refine"]),
}

def draw(path, folder, engine, flags, seed, spp, repeats, depth=6):
    exe,opts = engines[engine]
    pfm=folder/f"{engine}.pfm"
    subprocess.run([build/exe,path,pfm,str(spp),str(seed),str(depth),
                    *opts,*flags.split(),"--resident",str(repeats)],
                   check=True,stdout=subprocess.DEVNULL)
    meta=json.loads(pfm.with_suffix(".pfm.json").read_text())
    img=read_pfm(pfm).astype(float)
    assert len(meta["resident_ms"])==repeats and min(meta["resident_ms"])>0
    assert np.isfinite(img).all()
    return img,meta

def compare(tag,path,flags=base,spp=8,trials=seeds,repeats=7,ref_spp=2048,variants=None,batch_triangles=False):
    folder=root/tag
    folder.mkdir(exist_ok=True)
    stamp=folder/"input.rt"
    if stamp.exists() and stamp.read_bytes()!=path.read_bytes():
        raise ValueError("Scene changed. Select an unused output folder.")
    stamp.write_bytes(path.read_bytes())
    ref,floor=reference(path,folder,ref_spp,batch_triangles)
    rows=[]
    for seed in trials:
        order=list(variants or engines)
        random.Random(seed).shuffle(order)
        samples={}
        for label in order:
            engine,opts,count=variants[label] if variants else (label,flags,spp)
            x,m=draw(path,folder,engine,opts,seed,count,repeats)
            samples[label]=x
            np.save(folder/f"{label}-{seed}.npy",x.astype(np.float32))
            counts={}
            for kind in ("primary","shadow"):
                slots=m.get(kind+"_packets",0)*m.get(kind+"_width",0)
                if kind=="shadow":
                    slots+=m.get("shadow_scalar_fallback_rays",0)
                if slots:
                    assert m[kind+"_rays"]<=slots
                    counts[kind+"_slots"]=slots
            counts["shadow_scalar_fallback_calls"]=m.get("shadow_scalar_fallback_calls",0)
            counts["shadow_scalar_fallback_rays"]=m.get("shadow_scalar_fallback_rays",0)
            counts["shadow_packet_fallback_below"]=m.get("shadow_packet_fallback_below",0)
            rows.append(dict(seed=seed,label=label,engine=engine,flags=opts,spp=count,**counts,
                ref_spp=ref_spp,ref_mse=floor,ms=m["resident_ms"],
                fallbacks=m.get('refine_fallbacks'),custom_ms=m.get('custom_build_ms'),nodes=m['node_count'],active=m['bvh_active_bytes'],
                boxes=m['box_tests'],prims=m['primitive_tests'],build_ms=m["build_ms"],embree_ms=m.get("embree_build_ms"),
                bounce=m["bounce_rays"],shadow=m["shadow_rays"],primary=m["primary_rays"],
                l2=np.linalg.norm(x-ref)/np.linalg.norm(ref),mse=np.mean((x-ref)**2),
                bias=np.mean(x-ref)))
        for r in rows[-len(order):]:
            x=samples[r["label"]]
            delta=np.abs(x-samples["bvh8"])
            r.update(max_diff=delta.max(),changed_pixels=int((delta.max(axis=2)>1e-5).sum()),
                     large_pixels=int((delta.max(axis=2)>0.01).sum()))
            if r["label"]=="off":
                np.testing.assert_array_equal(x,samples["bvh8"])
        (folder/"rows.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
        print(tag,seed,flush=True)
    return summarize(folder,rows)

def summarize(folder,rows):
    methods=sorted(set(r["label"] for r in rows))
    def times(key):
        return np.array([np.median(r["ms"]) for r in rows if r["label"]==key])
    report=[]
    for key in methods:
        trials=[r for r in rows if r["label"]==key]
        ts=times(key)
        ratios=times("bvh8")/ts
        boot=np.random.default_rng(304).choice(ratios,(20000,len(ts)))
        images=np.stack([np.load(folder/f"{key}-{r['seed']}.npy") for r in trials]).astype(float)
        record=dict(label=key,ms=np.median(ts),speedup=np.median(ratios),
                    interval=np.quantile(np.median(boot,axis=1),[.025,.975]).tolist(),
                    wins=int((ratios>1).sum()),variance=images.var(axis=0,ddof=1).mean(),
                    max_diff=max(r["max_diff"] for r in trials),
                    embree_ms=np.median([r["embree_ms"] or 0 for r in trials]))
        for field in ("l2","changed_pixels","large_pixels","bounce","shadow","mse","bias"):
            record[field]=np.mean([r[field] for r in trials])
        report.append(record)
        print(folder.name,key,*[round(float(record[k]),6) for k in ("ms","speedup","l2","changed_pixels","large_pixels","max_diff")],flush=True)
    (folder/"summary.json").write_text(json.dumps(report,indent=1,allow_nan=False)+"\n")
    return report

if __name__=="__main__":
    for name in ("many_lights","triangles","specular","cornell"):
        compare(name,Path("scenes")/(name+".rt"),base if name=="many_lights" else simple)
    # Mitsuba roughconductor is a single-scattering reference. Use the
    # same single-scattering GGX material in both renderers.
    rough=root/"single.rt"
    rough.write_text(Path("scenes/rough.rt").read_text().replace("ggxauto ","ggx "))
    compare("single",rough,simple)
