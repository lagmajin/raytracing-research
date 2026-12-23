"""DXR PSO pairs with identical scene, seed and root bindings."""
from pathlib import Path
import json,random,subprocess,sys
import numpy as np
import mitsuba as mi
from reference import read_scene,mitsuba_scene,read_pfm
mi.set_variant("scalar_rgb")
root=Path("out/formula")
root.mkdir(exist_ok=True,parents=True)
def scene(name):
    return Path("scenes",name+".rt").read_text()
glass=scene("specular")
rough=scene("rough").replace("ggxauto","ggx:v").replace("0.53","0.125")
cases={"diffuse":scene("cornell"),"vndf":rough,"glass":glass,
       "tilted":rough.replace("0.65 0 0  0 0 0.65","0.65 .01 0  0 0 0.65"),
       "mixed":scene("rough").replace("ggxauto","ggx:mix")}
flags={}
if "--stress" in sys.argv:
    root=root/"stress"
    root.mkdir(exist_ok=True)
    inside=glass.replace(next(l for l in glass.splitlines() if l.startswith("camera ")),
                         "camera -.43 .43 .34 .57 .43 .34 0 1 0 110")
    twin=glass.replace("material red diffuse","material red mirror").replace("material green diffuse","material green mirror")
    cases={"inside":inside,"mirrors":twin,"bound":rough,"roulette":rough}
    flags={"bound":["--direct-budget","0.001"],"roulette":["--shadow-roulette","0.05"]}
if "--dag" in sys.argv:
    root=Path("out/dag")
    cases["held"]=rough.replace("0.125","0.38").replace("0.25","0.18").replace("0 1 4.3","0.23 1.12 4.1")
    cases["thin"]=rough.replace("0.65 0 0  0 0 0.65","0.11 0 0  0 0 0.65")
rows=[]
for name,text in cases.items():
    path=root/(name+".rt")
    path.write_text(text)
    model=mitsuba_scene(read_scene(path),mi,6)
    ref=np.array(mi.render(model,spp=1024,seed=629))
    for seed in (107,239,419):
        options=[1,2,15]+([4] if name in ("vndf","mixed","tilted") else [8] if name=="glass" else [])
        if "--stress" in sys.argv: options=[15]
        if "--dag" in sys.argv: options=[16,17]
        random.Random(seed).shuffle(options)
        for variant in [0]+options:
            f=root/"test.pfm"
            cmd=["build/rt_dxr",path,f,"16",str(seed),"6","--camera-strata","--resident","31"]
            cmd+=flags.get(name,[])
            if variant: cmd+=["--formula",str(variant)]
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            img=read_pfm(f).astype(float)
            m=json.loads(Path(str(f)+".json").read_text())
            assert np.isfinite(img).all() and img.min()>=0 and m["formula"]==variant
            rays=[m[k] for k in ("bounce_rays","shadow_rays","zero_skipped","bounded_skipped")]
            if not variant: base=img; counts=rays
            else: assert len(m["baseline_ms"])==31
            rows.append(dict(scene=name,seed=seed,variant=variant,rays=rays,changed=rays!=counts,
                error=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),dxil=m["shader_bytes"],
                delta=float(np.linalg.norm(img-base)/np.linalg.norm(base)),peak=float(abs(img-base).max()),
                pso_ms=m["pso_ms"],gpu=[x[0] for x in m["resident_ms"]],baseline=[x[0] for x in m["baseline_ms"]]))
        (root/"results.json").write_text(json.dumps(rows,indent=1)+"\n")
        print(name,seed,flush=True)
