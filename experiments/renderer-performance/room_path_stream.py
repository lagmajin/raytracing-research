"""Alternate local, global and fused queues with identical sampling."""
import json
import re
import subprocess
import sys
from pathlib import Path
from statistics import median
from PIL import Image
import numpy as np
from auto_lod import display
from transport_sweep import root, out, read_pfm


def run(api,room):
    scene = root/room/(room+".rt")
    build = Path("build-hybrid-preview-"+api)
    pfm = out/f"stream-{api}-{room}.pfm"
    if api=="dxr":
        cmd = [build/"Release/rt_dxr.exe",scene,pfm,"8","42","4","--compact-mesh","--no-stats"]
    else:
        s = build/"nri-shaders"
        cmd = [build/"Release/rt_nri_vk_gbuffer_probe.exe",scene,s/"nri_gbuffer.vert.spv",
               s/"nri_gbuffer.frag.spv","--position-mode","ray-plane","--direct-shadow",
               s/"nri_hybrid_direct_shadow.comp.spv",pfm,"--no-visibility","--allow-ambiguous-edges","--indirect-bounces",
               "3","--indirect-samples","8","--area-samples","1"]
    times = {m:[] for m in ("wave","global","stream")}
    images = {}
    checks = []
    for mode in (*times,*reversed(times)):
        proc = subprocess.run(cmd+["--path-"+mode,"--path-adaptive"],capture_output=True,text=True)
        if proc.returncode:
            raise RuntimeError((proc.returncode,proc.stderr[-500:],proc.stdout[-250:]))
        ms = (json.loads(pfm.with_suffix(".pfm.json").read_text())["gpu_dispatch_ms"] if api=="dxr"
              else float(re.search(r"\bworkload_ms=([0-9.]+)",proc.stdout)[1]))
        x = read_pfm(pfm)
        assert x.shape==(1080,1920,3) and np.isfinite(x).all() and x.max()>0
        times[mode].append(ms)
        images[mode] = x
        print(api,room,mode,ms,float(np.max(abs(x-images["wave"]))),flush=True)
        delta = x-images["wave"]
        diff = abs(display(x).astype(int)-display(images["wave"]))
        checks.append(dict(mode=mode,max_delta=float(abs(delta).max()),mse=float((delta**2).mean()),
                           changed=int((diff>0).sum()),max8=int(diff.max())))
        assert checks[-1]["mse"]<1e-10 and diff.max()<=1,checks[-1]
    sheet = Image.fromarray(np.concatenate([display(images[m]) for m in times],axis=1))
    sheet.save(pfm.with_suffix(".png"))
    sheet.resize((1080,203),Image.Resampling.LANCZOS).save(pfm.with_name(pfm.stem+"-thumb.png"))
    return dict(ms=times,median={k:median(v) for k,v in times.items()},checks=checks)


if __name__=="__main__":
    for room in sys.argv[1:] or ["kitchen","bathroom"]:
        for api in ("dxr","vulkan"):
            data=run(api,room)
            (out/f"stream-{api}-{room}.json").write_text(json.dumps(data,indent=2)+"\n")
