"""Resident single-frame training and reset after a lighting change."""
import json
import os
from pathlib import Path
import sys
import tempfile
from studio_denoise import np, Studio, read_pfm


def run(api,mode,scene,file,ref):
    with tempfile.TemporaryFile() as log:
        try:
            with Studio(api,scene,file,radiance=mode,log=log) as worker:
                row=dict(api=api,mode=mode,ready=worker.ready)
                row["gpu_ms"]=[worker.trace()["gpu_ms"] for _ in range(5)]
                images=[]
                for name,edit in (("initial",{}),("dim",dict(light=0,gain=0)),("repeat",dict(light=0,gain=0)),("restore",{})):
                    stats=worker.render(**edit)
                    rgb=read_pfm(file)
                    assert np.isfinite(rgb).all() and rgb.shape==(1080,1920,3)
                    images.append(rgb)
                    row[name]=dict(gpu_ms=stats["gpu_ms"],wall_ms=stats["total_ms"])
                    if ref:
                        row[name]["rmse"]=float(np.sqrt(np.mean((rgb-ref[len(images)-1])**2)))
                for key,i,j in (("delta",0,1),("repeat",1,2),("reset",0,3)):
                    row[key+"_rmse"]=float(np.sqrt(np.mean((images[i]-images[j])**2)))
                assert row["delta_rmse"]>0
                print(json.dumps(row,allow_nan=False),flush=True)
                return ref or images
        except Exception:
            log.seek(0)
            print(log.read().decode(errors="replace")[-800:],file=sys.stderr)
            raise


if __name__=="__main__":
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    with tempfile.TemporaryDirectory() as d:
        for api in ("dxr","vulkan"):
            ref=None
            for mode in ("control","pixel","mean","world"):
                ref=run(api,mode,Path(sys.argv[1]),Path(d)/"frame.pfm",ref)
