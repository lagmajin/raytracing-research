"""Compare cosine, first moment, and a non-negative directional network."""
import json
import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from studio_denoise import np, Studio, read_pfm


def trial(scene,file,api,mode,seed):
    with tempfile.TemporaryFile() as log:
        with Studio(api,scene,file,radiance=mode,seed=seed,log=log) as worker:
            worker.render()
            gpu=[worker.trace()["gpu_ms"] for _ in range(3)]
            rgb=read_pfm(file)
            assert rgb.shape==(1080,1920,3) and np.isfinite(rgb).all()
            return rgb,dict(seed=seed,gpu_ms=gpu,state_bytes=worker.ready["state_bytes"])


if __name__=="__main__":
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    with tempfile.TemporaryDirectory() as d:
        for api in ("dxr","vulkan"):
            control={}
            groups={m:[] for m in ("control","moment","relu")}
            for j,seed in enumerate((42,914,75013,409718) if api=="dxr" else (42,)):
                modes=list(groups)
                for mode in modes[j%3:]+modes[:j%3]:
                    rgb,row=trial(Path(sys.argv[1]),Path(d)/"frame.pfm",api,mode,seed)
                    if mode=="control":
                        control[seed]=rgb
                    groups[mode].append((rgb,row))
            for mode,group in groups.items():
                t=median(dt for _,r in group for dt in r["gpu_ms"])
                result=dict(api=api,mode=mode,ms=t,runs=[r for _,r in group])
                for rgb,row in group:
                    delta=rgb-control[row["seed"]]
                    row.update(delta_rmse=float(np.sqrt(np.mean(delta**2))),
                               changed=int(np.any(delta!=0,axis=2).sum()))
                if len(group)>1:
                    var=float(np.var(np.stack([rgb for rgb,_ in group]),axis=0,ddof=1).mean())
                    result.update(variance=var,variance_ms=t*var)
                print(json.dumps(result,allow_nan=False),flush=True)
