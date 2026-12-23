"""Compare primary query and material probes in one process, with A/A controls."""
from pathlib import Path
from reference import read_pfm
import numpy as np
import subprocess,json,random

root=Path("out/probe")
root.mkdir(parents=True,exist_ok=True)
rows=[]
for name in ("cornell","many_lights","specular"):
    scene=root/"test.rt"
    scene.write_text(Path("scenes",name+".rt").read_text().replace("size 64 64","size 512 512"))
    out=root/"out.pfm"
    for seed in (107,239,419):
        pairs=[(3,2),(3,3),(4,3)]
        random.Random(seed).shuffle(pairs)
        images={}
        for a,b in pairs:
            subprocess.run(["build/rt_dxr",scene,out,"16",str(seed),"6","--camera-strata",
                    "--no-stats","--resident","31","--probe",str(a),"--probe-base",str(b)],
                    check=True,stdout=subprocess.DEVNULL)
            m=json.loads(Path(str(out)+".json").read_text())
            x,y=[np.asarray(m[k])[:,0] for k in ("resident_ms","baseline_ms")]
            assert m["probe_base"]==b and m["probe"]==a and x.shape==y.shape==(31,)
            assert (x>0).all() and (y>0).all()
            img=read_pfm(out)
            assert np.isfinite(img).all() and img.max()>0
            if a in images: assert np.array_equal(images[a],img)
            images[a]=img
            rows.append(dict(name=name,seed=seed,probe=a,base=b,gpu=x.tolist(),control=y.tolist()))
        assert not np.array_equal(images[3],images[4])
    (root/"pairs.json").write_text(json.dumps(rows,indent=1)+"\n")
    for a,b in pairs:
        g=[r for r in rows if (r["name"],r["probe"],r["base"])==(name,a,b)]
        x,y=[np.concatenate([r[k] for r in g]) for k in ("gpu","control")]
        print(name,a,b,np.round([np.median(x),np.median(y),*np.percentile(x/y,[5,50,95]),
                                         np.median(x-y)],5),flush=True)
