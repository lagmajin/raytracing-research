"""Run external NVIDIA RELAX on live RGB and normal/depth sequences from either API."""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from live_temporal import command, update

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("api",choices=["dxr","vulkan"])
parser.add_argument("build",type=Path)
parser.add_argument("probe",type=Path)
parser.add_argument("--root",type=Path,default=Path("out/interiors"))
args=parser.parse_args()
for room in ("bathroom","kitchen"):
    d=args.root/room
    with tempfile.TemporaryDirectory(dir=d) as tmp:
        f=Path(tmp)/"input.pfm"
        frames=[]
        with subprocess.Popen(command(args.api,args.build,d,f,"--nrd-input"),text=True,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            update(proc)
            for i,x in enumerate((.003,.002,.001,0,0,0,0,0)):
                update(proc,f"view {x} 0 0")
                p=Path(tmp)/f"{i}.pfm"
                f.replace(p)
                Path(str(f)+".guide").replace(str(p)+".guide")
                Path(str(p)+".offset").write_text(f"{x} 0 0")
                frames.append(p)
            print("quit",file=proc.stdin,flush=True)
            if proc.wait():
                raise RuntimeError("input failure")
        start=time.perf_counter()
        subprocess.run([args.probe,"--live-sequence",d/(room+".rt"),"1920","1080",*frames],check=True)
        print(room,args.api,"RELAX sequence seconds", time.perf_counter()-start,flush=True)
        for i,label in ((3,"moving"),(7,"paused")):
            shutil.copyfile(str(frames[i])+".denoised.pfm",d/f"{args.api}-relax-{label}.pfm")
            shutil.copyfile(frames[i],d/f"{args.api}-input-{label}.pfm")
