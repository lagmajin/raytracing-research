"""Compare both APIs against the same independent-seed DXR reference."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import numpy as np
from studio_service import Studio

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm


def image(api, mode, spp, seed):
    os.environ["RT_STUDIO_LOCAL"] = mode
    with Studio(api, scene, path, spp=spp, seed=seed) as studio:
        studio.render()
    return read_pfm(path), hashlib.sha256(path.read_bytes()).hexdigest()


if __name__ == "__main__":
    scene = Path(sys.argv[1])
    for name in list(os.environ):
        if name.startswith("RT_STUDIO_"):
            del os.environ[name]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"probe.pfm"
        seeds = [int(s) for s in sys.argv[2:]] or [914]
        refs = [image("dxr","64",48,seed) for seed in seeds]
        ref = np.mean([rgb for rgb,_ in refs],axis=0)
        refhash = [digest for _,digest in refs]
        for api in ("dxr","vulkan"):
            for mode in ("64","projected"):
                rgb, digest = image(api,mode,12,42)
                print(json.dumps(dict(api=api,mode=mode,reference=refhash,sha256=digest, seeds=seeds,
                                      individual_mse=[float(np.mean((rgb-r)**2)) for r,_ in refs],
                                      mse=float(np.mean((rgb-ref)**2)),mean_delta=float(np.mean(rgb-ref)))),
                      flush=True)
