"""Sampler repeatability, non-square fallback and CPU image checks."""
import json,subprocess
from pathlib import Path
import numpy as np
import mitsuba as mi
from reference import read_scene,mitsuba_scene,read_pfm
mi.set_variant("scalar_rgb")
root=Path("out/stream")
root.mkdir(exist_ok=True,parents=True)
scene=Path("scenes/cornell.rt")
ref=np.array(mi.render(mitsuba_scene(read_scene(scene),mi,8),spp=2048,seed=538))
rows=[]
def draw(exe,k,spp,seed):
    f=root/"sample.pfm"
    subprocess.run(["build/"+exe,scene,f,str(spp),str(seed),"8","--camera-"+k],
                   check=True,stdout=subprocess.DEVNULL)
    meta=json.loads(Path(str(f)+".json").read_text())
    actual="iid" if spp==7 and k in ("mj","cmj","strata") else k
    assert meta["camera_sampler"]==actual
    return read_pfm(f)
for exe in ("rt_render","rt_dxr"):
    iid=draw(exe,"iid",7,531)
    for k in ("mj","cmj","sobol"):
        x=draw(exe,k,7,531)
        assert np.array_equal(x,iid)==(k!="sobol")
        assert np.array_equal(draw(exe,k,36,81),draw(exe,k,36,81))
    for k in ("iid","pair","strata","mj","cmj","sobol"):
        for seed in (91,169,313):
            img=draw(exe,k,16,seed)
            err=float(np.linalg.norm(img-ref)/np.linalg.norm(ref))
            assert err<.20
            rows.append(dict(exe=exe,method=k,spp=16,seed=seed,full=err))
    print(exe,"passed",flush=True)
(root/"cornell.json").write_text(json.dumps(rows,indent=2)+"\n")
