"""Full-HD translating camera and pause test. Command RTT excludes file writing."""
import argparse
from pathlib import Path
import subprocess
import time
import statistics
import re
import shutil
import json

def command(api,build,d,f,mode):
    scene=d/(d.name+".rt")
    if api=="dxr":
        return [build/"Release/rt_dxr.exe",scene,f,"1","42","4","--compact-mesh","--no-stats",mode]
    s=build/"nri-shaders"
    return [build/"Release/rt_nri_vk_gbuffer_probe.exe",scene,s/"nri_gbuffer.vert.spv",
            s/"nri_gbuffer.frag.spv","--position-mode","ray-plane","--direct-shadow",
            s/"nri_hybrid_direct_shadow.comp.spv",f,"--no-visibility","--allow-ambiguous-edges",
            "--area-samples","1","--indirect-bounces","4","--indirect-samples","1",mode]

def update(proc,cmd=None):
    if cmd:
        print(cmd,file=proc.stdin,flush=True)
    result=None
    for line in proc.stdout:
        if line.startswith("view_ready"):
            return result
        if line.startswith("view_error"):
            raise RuntimeError(line)
        if line.startswith("view_done"):
            result=[float(x) for x in re.findall(r"=([\d.eE+-]+)",line)]
    raise RuntimeError("renderer stopped")

def bench(api,build,d,n,gpu_only):
    op="trace" if gpu_only else "step"
    f=d/(api+"-temporal.pfm")
    with subprocess.Popen(command(api,build,d,f,"--temporal-view"),text=True,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
        update(proc)
        def save(label):
            update(proc,"view 0 0 0")
            shutil.copyfile(f,d/(api+"-"+label+".pfm"))
        save("raw1")
        for i in range(4):
            update(proc,f"trace {0.001*i} 0 0")
        start=time.perf_counter()
        samples=[update(proc,f"{op} {0.04*(n-i)/n} 0 0") for i in range(n)]
        elapsed=time.perf_counter()-start
        save("moving")
        for _ in range(31):
            update(proc,"trace 0 0 0")
        save("paused")
        print("quit",file=proc.stdin,flush=True)
        if proc.wait():
            raise RuntimeError("renderer failure")
    gpu,wall,*other=zip(*samples)
    stats=dict(room=d.name,api=api,count=n,gpu_ms=statistics.mean(gpu),
               wall_ms=statistics.mean(wall),fps=n/elapsed,p95_ms=sorted(wall)[int(n*.95)])
    if other: stats["raster_ms"]=statistics.mean(other[0])
    print(stats,flush=True)
    f.with_suffix(".trace.json" if gpu_only else ".json").write_text(json.dumps(dict(stats,samples=samples)))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=["dxr","vulkan"])
    parser.add_argument("build",type=Path)
    parser.add_argument("--root",type=Path,default=Path("out/interiors"))
    parser.add_argument("--count",type=int,default=100)
    parser.add_argument("--gpu-only",action="store_true",help="omit per-step image readback")
    parser.add_argument("--reference",action="store_true",help="also render a 64 sample reference")
    args=parser.parse_args()
    for room in ["bathroom","kitchen"]:
        d=args.root/room
        bench(args.api,args.build,d,args.count,args.gpu_only)
        if args.reference:
            cmd=command(args.api,args.build,d,d/(args.api+"-ref64.pfm"),"--local-scene")
            if args.api=="dxr":
                cmd[3:5]=["64","1901"]
            else:
                cmd+=["--resident-frames","64","--gpu-mean"]
            subprocess.run(cmd,check=True)
