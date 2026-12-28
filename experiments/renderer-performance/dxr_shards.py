"""Issue 83. Independent DXGI devices, one deterministic seed per film batch."""
from concurrent.futures import ThreadPoolExecutor
import argparse
from pathlib import Path
import sys
import tempfile
import subprocess
import json
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from merge_films import merge


def assign(total, seed, weights):
    if not weights or min(weights)<1 or total<1 or seed<0 or seed+total>2**31:
        raise ValueError("positive weights, samples and representable unique seeds required")
    # Partition by cumulative work, skipping empty devices for tiny budgets.
    cuts=[total*sum(weights[:i])//sum(weights) for i in range(len(weights)+1)]
    jobs=[(i,seed+a,b-a) for i,(a,b) in enumerate(zip(cuts,cuts[1:])) if b>a]
    return jobs


def check(jobs,total,seed):
    # The prefix range is a scheduling label. Each actual ray is identified by
    # (batch seed, local sample index), independent of device or completion order.
    expected=seed
    for _,start,count in sorted(jobs,key=lambda j:j[1]):
        if start!=expected or count<1:
            raise ValueError("missing or repeated sample range")
        expected+=count
    if expected!=seed+total:
        raise ValueError("incomplete sample domain")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("exe",type=Path)
    p.add_argument("scene",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--devices",type=int,nargs="+",default=[0])
    p.add_argument("--weights",type=int,nargs="+")
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--spp",type=int,default=4)
    p.add_argument("--serial",action="store_true")
    args=p.parse_args()
    weights=args.weights or [1]*len(args.devices)
    if len(weights)!=len(args.devices) or min(args.devices)<0:
        p.error("supply one weight per DXGI index")
    jobs=assign(args.spp,args.seed,weights)
    check(jobs,args.spp,args.seed)
    start=time.perf_counter()
    with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
        def render(job):
            i,seed,count=job
            film=Path(tmp)/f"{i}.pfm"
            subprocess.run([args.exe,args.scene,film,str(count),str(seed),"4",
                            "--adapter-index",str(args.devices[i]),"--compact-mesh","--no-stats",
                            "--local-scene","--pipeline-setup"],check=True,stdout=subprocess.PIPE)
            info=json.loads(Path(str(film)+".json").read_text())
            if info["spp"]!=count or info["seed"]!=seed:
                raise RuntimeError("batch identity mismatch")
            return film,info["gpu_dispatch_ms"]
        with ThreadPoolExecutor(max_workers=1 if args.serial else len(set(args.devices))) as pool:
            results=list(pool.map(render,jobs))
        begin=time.perf_counter()
        merge([r[0] for r in results],[j[2] for j in jobs],args.out)
        end=time.perf_counter()
        print(json.dumps(dict(jobs=jobs,devices=args.devices,dispatch_ms=[r[1] for r in results],
                              merge_ms=1000*(end-begin),wall_ms=1000*(end-start))))


if __name__=="__main__":
    main()
