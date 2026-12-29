"""Run isolated Junkshop shots ABBA under a bounded external CuPy workload."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


def competitor(duty):
    import cupy as cp
    done=threading.Event()

    def watch():
        sys.stdin.read()
        done.set()

    threading.Thread(target=watch,daemon=True).start()
    a=cp.full((2048,2048),.001,dtype="f")
    b=cp.empty_like(a)

    def work():
        for _ in range(8):
            cp.matmul(a,a,out=b)
        cp.cuda.Stream.null.synchronize()

    work()
    print("ready",flush=True)
    start=time.monotonic()
    busy=0.
    while not done.is_set() and time.monotonic()-start<60:
        t=time.monotonic()
        work()
        busy+=time.monotonic()-t
        done.wait(max(0,busy*100/duty-(time.monotonic()-start)))
    print("host_work_fraction",busy/(time.monotonic()-start))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--duty",type=int,default=0,help="host work percentage, 0 disables contention")
    parser.add_argument("--api",choices=("dxr","vulkan"),nargs="+",default=("dxr","vulkan"))
    parser.add_argument("--reverse",action="store_true",help="run BAAB instead of ABBA in a separate output folder")
    parser.add_argument("--worker",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not 0<=args.duty<=100:
        parser.error("duty must be 0..100")
    if args.worker:
        if args.duty:
            competitor(args.duty)
        return
    args.out.mkdir(parents=True,exist_ok=True)
    reference={}
    env={k:v for k,v in os.environ.items() if not k.startswith("RT_STUDIO_") or
         k in ("RT_STUDIO_CACHE","RT_STUDIO_STREAM","RT_STUDIO_SNAPSHOT")}
    env.update(RT_STUDIO_NATIVE="1",RT_STUDIO_TIMING="1",RT_STUDIO_LUT="1",
               RT_STUDIO_INDIRECT="1",RT_STUDIO_LOCAL="64")
    for i in range(4):
        for api in args.api:
            tag=f"load{args.duty}r{i}"
            path=args.out/f"{tag}-{api}.log"
            cmd=[sys.executable,str(Path(__file__).with_name("studio_ab.py")),api,
                 str(args.scene),str(args.out/tag)]
            cmd+=(["--junkshop-shot"] if (i in (1,2)) != args.reverse else ["--spp","12","--selectors","tree"])
            load=None
            try:
                if args.duty:
                    load=subprocess.Popen([sys.executable,__file__,*sys.argv[1:],"--worker"],
                                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
                    if load.stdout.readline().strip()!="ready":
                        raise RuntimeError("CuPy worker failed")
                    time.sleep(.7)
                with path.open("w") as f:
                    subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
                if load and load.poll() is not None:
                    raise RuntimeError("worker stopped before render completed")
            finally:
                if load:
                    load.stdin.close()
                    load.wait(timeout=65)
                    print(load.stdout.read().strip(),flush=True)
            row=json.loads(path.read_text().splitlines()[-1])
            if reference.setdefault(api,row["sha256"])!=row["sha256"]:
                raise RuntimeError(f"image mismatch in {path}")
            print(tag,api,row["gpu_ms"],row["draw_seconds"],flush=True)


if __name__=="__main__":
    main()
