"""#84: per-backend camera reconnection with a fixed current view."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import shutil
import sys
import time

import numpy as np
from PIL import Image

from live_indirect import display
from transport_sweep import read_pfm, root, out


def run(api, room, mode, small=False):
    scene = root/room/("small.rt" if small else room+".rt")
    pose = list(map(float,scene.read_text().splitlines()[1].split()[1:7]))
    pose[0] -= .008
    pose[3] -= .008
    f = out/f"reconnect-{api}-{room}-{mode}.pfm"
    n = 48 if mode=="ref" else 12
    build = Path("build-hybrid-preview-"+api)
    if api=="dxr":
        cmd = [build/"Release/rt_dxr.exe",scene,f,"2","109" if mode=="ref" else "42","4",
               "--compact-mesh","--no-stats","--batch-passes",str(n),"--submit-passes","4"]
    else:
        s = build/"nri-shaders"
        cmd = [build/"Release/rt_nri_vk_gbuffer_probe.exe",scene,s/"nri_gbuffer.vert.spv",
               s/"nri_gbuffer.frag.spv","--position-mode","ray-plane","--direct-shadow",
               s/"nri_hybrid_direct_shadow.comp.spv",f,"--no-visibility","--allow-ambiguous-edges",
               "--area-samples","2","--indirect-bounces","3","--indirect-samples","2","--resident-frames",str(n)]
    cmd += ["--pipeline-setup","--gpu-mean"]
    if mode!="ref":
        cmd += ["--adaptive-error","0.005"]
        if mode=="base":
            cmd.append("--band-shadow")
    if mode in ("reuse","foot","early"):
        cmd += ["--compact-gi","--previous-camera",*map(str,pose)]
    if mode=="early":
        cmd.append("--early-footprint-gi")
    if mode=="foot":
        cmd.append("--footprint-gi")
    start=time.perf_counter()
    p=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,check=True)
    wall=1000*(time.perf_counter()-start)
    if api=="dxr":
        meta=json.loads(f.with_suffix(".pfm.json").read_text())
        gpu=meta["gpu_dispatch_ms"]
        size=meta["batch_readback_bytes"]
    else:
        gpu=float(re.search(r"\bworkload_ms=([0-9.]+)",p.stdout)[1])
        size=int(re.search(r"\breadback_bytes=(\d+)",p.stdout)[1])
    x=read_pfm(f,dtype=np.float32)
    if size!=x.shape[0]*x.shape[1]*16:
        raise RuntimeError("unexpected image transfer")
    if not np.isfinite(x).all():
        raise ValueError("nonfinite image")
    print(api,room,mode,gpu,wall,hashlib.sha256(x).hexdigest()[:12],flush=True)
    return x,dict(mode=mode,readback_bytes=size,gpu_ms=gpu,process_ms=wall,sha256=hashlib.sha256(x).hexdigest())


if __name__=="__main__":
    if len(sys.argv)>1:
        run(*sys.argv[1:],small=True)
        sys.exit()
    shutil.copyfile(Path(__file__).with_name("room-comparison.html"),out/"room-comparison.html")
    results={}
    for room in ("bathroom","kitchen"):
        for api in ("dxr","vulkan"):
            ref,reference=run(api,room,"ref")
            rows=[]
            images=[display(ref)]
            Image.fromarray(images[0]).save(out/f"reconnect-{api}-{room}-ref.png")
            for i,mode in enumerate(("base","reuse","foot","early","early","foot","reuse","base")):
                x,row=run(api,room,mode)
                delta=x.astype(np.float64)-ref
                row.update(mse=float(np.mean(delta**2)),signed=float(delta.mean()),
                           smape=float(np.mean(2*np.abs(delta)/(np.abs(x)+np.abs(ref)+.01))))
                rows.append(row)
                if i<4:
                    images.append(display(x))
                    Image.fromarray(images[-1]).save(out/f"reconnect-{api}-{room}-{mode}.png")
            key=f"{room}-{api}"
            Image.fromarray(np.concatenate(images,axis=1)).resize((2400,270)).save(out/(key+"-compare.png"))
            results[key]=dict(reference=reference,rows=rows)
            Path("docs/measurements/room-reconnect.json").write_text(
                json.dumps(results,indent=2)+"\n",newline="\n")
