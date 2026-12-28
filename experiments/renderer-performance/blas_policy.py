"""Issue 87. Compare DXR build flags without changing triangle layout."""
import json,subprocess,statistics,hashlib,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm

for room in ["bathroom","kitchen"]:
    d=Path("out/interiors")/room
    for policy in ["trace","memory","build"]:
        f=d/("i87-"+policy+".pfm")
        subprocess.run(["build-hybrid-preview-dxr/Release/rt_dxr.exe",d/(room+".rt"),f,
                        "1","42","4","--no-stats","--local-scene","--compact-faces",
                        "--index-vertices","--blas-policy",policy,"--resident","12"],
                       check=True,stdout=subprocess.DEVNULL)
        j=json.loads(Path(str(f)+".json").read_text())
        rgb=read_pfm(f)
        if policy=="trace":
            reference=rgb
        e=rgb-reference
        print(room,policy,j["triangle_blas_alloc_bytes"],j["gpu_as_build_ms"],
              statistics.median(t[0] for t in j["resident_ms"]),
              hashlib.sha256(f.read_bytes()).hexdigest(),np.any(e!=0,axis=2).sum(),
              np.abs(e).max(),np.sqrt(np.mean(e*e)),flush=True)
