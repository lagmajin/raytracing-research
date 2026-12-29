"""DXR 1 spp observations for a discrete lens/film transport audit."""
import json
import os
from pathlib import Path
import sys
import tempfile
from studio_denoise import np, Studio, read_pfm

# Top-down frame coordinates. The shader indexes threads in film order.
regions={"hair":(1160,380),"dark":(100,640),"foreground":(1500,830),"glass":(742,460)}


def capture(scene,out):
    out.mkdir(parents=True,exist_ok=True)
    seeds=np.random.default_rng(471).integers(1,2**31,size=32)
    with tempfile.TemporaryDirectory() as d:
        file=Path(d)/"sample.pfm"
        for i,s in enumerate(seeds):
            with tempfile.TemporaryFile() as log:
                try:
                    with Studio("dxr",scene,file,spp=1,seed=int(s),denoise="raw",log=log) as worker:
                        stats=worker.render()
                except Exception:
                    log.seek(0)
                    print(log.read().decode(errors="replace")[-900:],file=sys.stderr)
                    raise
            rgb=read_pfm(file,dtype=np.float32)
            assert rgb.shape==(1080,1920,3)
            crops=np.stack([rgb[y:y+128,x:x+128] for x,y in regions.values()])
            np.savez(out/f"lens{i}.npz",seed=s,crops=crops)
            print(json.dumps(dict(seed=int(s),gpu_ms=stats["gpu_ms"],index=i)),flush=True)


if __name__=="__main__":
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    capture(Path(sys.argv[1]),Path(sys.argv[2]))
