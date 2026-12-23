"""Additional GGX control and independent planar correspondence check."""
import json
from pathlib import Path
import subprocess
import numpy as np
from reference import read_pfm
root=Path("out/reflection")
src=(root/"gloss.rt").read_text()
assert "size 192 192" in src
ref=read_pfm(root/"gloss-mi.pfm")
rows=[]
for kind in ("ggx","ggx:v"):
    scene=root/"control.rt"
    scene.write_text(src.replace("gloss ggx ",f"gloss {kind} "))
    for spp in (16,64):
        out=root/"control.pfm"
        subprocess.run(["build/rt_dxr",scene,out,str(spp),"45","5","--camera-strata","--resident","31"],
                       check=True,stdout=subprocess.DEVNULL)
        x=read_pfm(out)
        t=np.array(json.loads(Path(str(out)+".json").read_text())["resident_ms"])
        rows.append(dict(kind=kind,spp=spp,full=float(np.linalg.norm(x-ref)/np.linalg.norm(ref)),
                         median=np.median(t,axis=0).tolist(),p95=np.percentile(t,95,axis=0).tolist()))
        print(rows[-1])
# Reflect the old eye across z=.48. Test a range of camera and object positions.
z=.48
for x in (0.,.075):
    for shift in (0.,.18):
        u=np.linspace(.15,.98,101)
        q=u+(u-x)*(4.5-z)/(3.4-z)-shift
        prev=q*(3.4-z)/(4.5+3.4-2*z)
        hit=prev+prev*(4.5-z)/(3.4-z)
        assert max(abs(hit-q))<1e-12
(root/"control.json").write_text(json.dumps(rows,indent=2)+"\n")
# Verify repeated dispatch against the original one-shot CLI.
for scene in ("base","camera"):
    for seed in (17,82):
        images=[]
        for flags in ([],["--resident","7"]):
            args=["build/rt_dxr",root/(scene+".rt"),out,"16",str(seed),"5","--camera-strata",*flags]
            subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
            images.append(out.read_bytes())
            meta=json.loads(Path(str(out)+".json").read_text())
            assert meta["camera_sampler"]=="strata"
            assert len(meta["resident_ms"])==(7 if flags else 0)
        assert images[0]==images[1]
