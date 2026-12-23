"""Check paired sample streams and measure 6x6 strata on the held-out bright small lamp."""
import json
from pathlib import Path
import subprocess
import numpy as np
from reference import read_pfm
import time
root=Path("out/lighting")
ref=sum(read_pfm(root/f"small-{i}.pfm").astype(float) for i in [321,654])/2
scene=root/"small-lit.rt"
for exe in ("rt_render","rt_dxr"):
    data=[]
    for method in ("iid","strata"):
        path=root/f"{exe}.pfm"
        subprocess.run(["build/"+exe,scene,path,"7","19","8","--camera-"+method],check=True,stdout=subprocess.DEVNULL)
        meta=json.loads(Path(str(path)+".json").read_text())
        assert meta["camera_sampler"]=="iid" and meta["strata_requested"]==(method=="strata")
        data.append(path.read_bytes())
    assert data[0]==data[1]
rows=[]
for seed in range(211,216):
    t=time.perf_counter()
    subprocess.run(["build/rt_dxr",scene,path,"36",str(seed),"8","--camera-strata"],check=True,stdout=subprocess.DEVNULL)
    wall=(time.perf_counter()-t)*1000
    rows.append(dict(seed=seed,spp=36,scene="small",wall_ms=wall,
        ms=json.loads(Path(str(path)+".json").read_text())["gpu_dispatch_ms"],
        full=np.linalg.norm(read_pfm(path)-ref)/np.linalg.norm(ref)))
(root/"extra.json").write_text(json.dumps(rows,indent=2)+"\n")
print(np.mean([r["full"] for r in rows]),np.median([r["ms"] for r in rows]),np.median([r["wall_ms"] for r in rows]))
