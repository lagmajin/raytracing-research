"""Measure warmed GPU-resident motion including denoising, excluding presentation."""
from live_temporal import command,update
from pathlib import Path
import argparse,json,subprocess,time,statistics,shutil

def run(api,d,label,count,dxr):
    out=d/(api+"-"+label+".pfm")
    mode="--temporal-view" if label=="history" else "--live-nrd-flat" if label=="flat" else "--live-nrd"
    cmd=command(api,Path("build-hybrid-preview-"+api),d,out,mode)
    if api=="dxr" and dxr: cmd[0]=dxr
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
        update(proc)
        def pose(i,op="rotate-trace"):
            t=i/count
            return update(proc,f"{op} {0.06*t} {-0.02*t} {0.04*t} 0 0")
        for i in range(count+12,count,-1):
            pose(i)
        start=time.perf_counter()
        samples=[]
        elapsed=[]
        last=start
        for i in range(count,0,-1):
            samples.append(pose(i))
            now=time.perf_counter()
            elapsed.append((now-last)*1000)
            last=now
        fps=count/(last-start)
        pose(0,"rotate")
        shutil.copyfile(out,d/(api+"-"+label+"-moving.pfm"))
        for _ in range(31):
            pose(0)
        pose(0,"rotate")
        print("quit",file=proc.stdin,flush=True)
        if proc.wait():
            raise RuntimeError("renderer failed")
    gpu,wall,*_=zip(*samples)
    result=dict(api=api,room=d.name,mode=label,count=count,fps=fps,
                gpu=statistics.mean(gpu),p95=sorted(wall)[int(.95*count)],
                late=sum(t>1000/60 for t in wall),maximum=max(wall),rtt_late=sum(t>1000/60 for t in elapsed),rtt_max=max(elapsed))
    print(result,flush=True)
    out.with_suffix(".json").write_text(json.dumps(dict(result,samples=samples,rtt_ms=elapsed)))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("label",choices=["history","flat","virtual"])
    p.add_argument("--count",type=int,default=100)
    p.add_argument("--api",choices=["dxr","vulkan"])
    p.add_argument("--dxr",type=Path,help="override DXR executable")
    args=p.parse_args()
    for api in ([args.api] if args.api else ["dxr","vulkan"]):
        for room in ("bathroom","kitchen"):
            run(api,Path("out/interiors")/room,args.label,args.count,args.dxr)
