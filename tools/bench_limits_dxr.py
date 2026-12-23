"""Separate resident GPU stages from overlapping CPU waits and stream throughput."""
import json,subprocess
from pathlib import Path
from reference import read_scene,mitsuba_scene,read_pfm
import numpy as np
import mitsuba as mi

root=Path("out/limits")
root.mkdir(parents=True,exist_ok=True)
mi.set_variant("scalar_rgb")
def run(scene,out,seed,*opts):
    subprocess.run(["build/rt_dxr",scene,out,"16",str(seed),"6","--camera-strata",*opts],
                   check=True,stdout=subprocess.DEVNULL)
    return json.loads(Path(str(out)+".json").read_text())

rows=[]
for scene,n in (("cornell",64),("specular",64),("many_lights",64),("cornell",192)):
    text=Path("scenes",scene+".rt").read_text().replace("size 64 64",f"size {n} {n}")
    path=root/"static.rt"
    path.write_text(text)
    model=mitsuba_scene(read_scene(path),mi,6)
    ref=np.array(mi.render(model,spp=1024,seed=629)).astype(float)
    for seed in (107,239,419):
        out=root/"frame.pfm"
        run(path,out,seed)
        control=read_pfm(out).astype(float)
        m=run(path,out,seed,"--formula","15","--resident","31")
        img=read_pfm(out).astype(float)
        assert np.isfinite(img).all() and len(m["copy_wait_ms"])==31
        assert len(m["baseline_ms"])==len(m["resident_ms"])==31
        err=lambda x: float(np.linalg.norm(x-ref)/np.linalg.norm(ref))
        rows.append(dict(scene=scene,n=n,seed=seed,ref=err(img),control=err(control),
                         delta=float(np.linalg.norm(img-control)/np.linalg.norm(control)),
                         **{k:v for k,v in m.items() if k.endswith("_ms") or k in ("adapter","image_bytes")}))
    (root/"resident.json").write_text(json.dumps(rows,indent=1)+"\n")
    g=rows[-3:]
    a,b,c=[np.concatenate([r[k] for r in g]) for k in ("resident_ms","baseline_ms","copy_wait_ms")]
    print(scene,n,np.round([*np.median(a,axis=0),*np.median(b,axis=0),*np.median(c,axis=0),
          np.median(a[:,0]/b[:,0]),np.median([r["ref"] for r in g]),max(r["delta"] for r in g)],6),flush=True)

motion=[]
for n in (64,192):
    path=root/"mobile.rt"
    scene=Path("scenes/cornell.rt").read_text().replace("size 64 64",f"size {n} {n}")
    path.write_text("\n".join(s for s in scene.splitlines() if not s.startswith("sphere blue")))
    poses=root/"poses.txt"
    poses.write_text("".join(f"{.003*i} {.006*i}\n" for i in range(48)))
    for seed in (107,240,419):
        images=[]
        for slots in ((1,3) if seed%2 else (3,1)):
            out=root/"frames.raw"
            m=run(path,out,seed,"--stream",poses,str(slots),"0")
            images.append(np.fromfile(out,"<f4"))
            assert np.isfinite(images[-1]).all() and images[-1].size==48*n*n*4
            motion.append(dict(n=n,seed=seed,**m))
            print(n,seed,slots,round(m["wall_ms"]/48,5),np.round(np.median(m["timings"],axis=0),5),flush=True)
        assert np.array_equal(*images)
    (root/"motion.json").write_text(json.dumps(motion,indent=1)+"\n")
