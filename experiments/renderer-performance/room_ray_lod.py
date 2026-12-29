"""Ray LOD smoke and quality check. Use converted room small.rt files."""
import json
import subprocess
import re
from pathlib import Path
import numpy as np
from transport_sweep import out, root, read_pfm


def command(api, room, level, full=False, *, scene=None, target=None):
    scene = scene or root/room/(room+".rt" if full else "small.rt")
    f = target or out/f"lod-{api}-{room}-{level}.pfm"
    b = Path("build-hybrid-preview-"+api)
    n = (8 if level=="ref" else 2) if full else (32 if level=="ref" else 6)
    if api=="dxr":
        cmd = [b/"Release/rt_dxr.exe",scene,f,"4","42","5","--compact-mesh",
               "--no-stats","--batch-passes",str(n),"--submit-passes","2"]
    else:
        s = b/"nri-shaders"
        cmd = [b/"Release/rt_nri_vk_gbuffer_probe.exe",scene,s/"nri_gbuffer.vert.spv",
               s/"nri_gbuffer.frag.spv","--position-mode","ray-plane","--direct-shadow",
               s/"nri_hybrid_direct_shadow.comp.spv",f,"--no-visibility","--allow-ambiguous-edges",
               "--area-samples","2","--indirect-bounces","4","--indirect-samples","4",
               "--resident-frames",str(n)]
    cmd += ["--gpu-mean","--pipeline-setup"]
    if level in ("both","shader","texture","combo"):
        if level in ("both","shader","combo"): cmd.append("--shader-lod")
        if level in ("both","texture","combo"): cmd.append("--texture-lod")
        if level=="combo": cmd += ["--ray-lod","quality"]
    elif level not in ("ref","default"):
        cmd += ["--ray-lod",level]
    return cmd, f


def draw(api, room, level, full=False, *, scene=None, target=None):
    cmd, f = command(api,room,level,full,scene=scene,target=target)
    p = subprocess.run(cmd,text=True,stdout=subprocess.PIPE,check=True)
    if api=="dxr":
        gpu = json.loads(f.with_suffix(".pfm.json").read_text())["gpu_dispatch_ms"]
    else:
        gpu = float(re.search(r"\bworkload_ms=([0-9.]+)",p.stdout)[1])
    x = read_pfm(f)
    if x.shape!=((1080,1920,3) if full else (180,320,3)) or not np.isfinite(x).all():
        raise ValueError("unexpected LOD render dimensions or pixels")
    if not np.isfinite(gpu) or gpu<=0:
        raise ValueError("invalid GPU timestamp")
    return x,gpu


if __name__=="__main__":
    results={}
    for api in ("dxr","vulkan"):
        for room in ("bathroom","kitchen"):
            ref,_=draw(api,room,"ref")
            baseline,_=draw(api,room,"default")
            rows=[]
            for level in ("off","quality","balanced","fast","fast","balanced","quality","off"):
                x,gpu=draw(api,room,level)
                changed=int(np.any(x!=baseline,axis=2).sum())
                if (level=="off") != (changed==0):
                    raise RuntimeError((api,room,level,changed))
                rows.append(dict(level=level,gpu_ms=gpu,changed=changed,
                                 mse=float(np.mean((x-ref)**2)),mean_delta=float((x-baseline).mean())))
                print(api, room, rows[-1], flush=True)
            results[api+"-"+room]=rows
    Path("docs/measurements/ray-lod.json").write_text(json.dumps(results,indent=2)+"\n",newline="\n")
