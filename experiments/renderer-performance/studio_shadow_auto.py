"""Calibrate four shadow bounces with paired GPU timestamps, then render locally."""
import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time


def candidate(rows):
    # Separate / fused / fused / separate. Require the win in both orders.
    if len(rows)!=4 or len({r["sha256"] for r in rows})!=1:
        return 0
    if any(len(r["depth"])!=4 or any(not math.isfinite(v) or v<=0 for v in r["depth"])
           or not 0<r["gpu_ms"]<=500 for r in rows):
        return 0
    return sum(1<<i for i in range(4)
               if all(rows[b]["depth"][i]<.97*rows[a]["depth"][i] for a,b in ((0,1),(3,2))))


def accept(control, trials):
    return all(r["sha256"]==control["sha256"] and 0<r["gpu_ms"]<.97*control["gpu_ms"]
               for r in trials) and 0<control["gpu_ms"]<=500 and len(trials)==2


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=("dxr","vulkan"))
    parser.add_argument("scene",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--frames",type=int,default=10)
    parser.add_argument("--force-flow",action="store_true",help="also split idle DXR submissions for A/B")
    args=parser.parse_args()
    if not 1<=args.frames<=64:
        parser.error("frames must be 1..64")
    args.out.mkdir(exist_ok=True,parents=True)
    env=os.environ.copy()
    for name in ("STAGES","FRAMES","LOCAL","FLOW","PACE","GRAPH","BOUNCE","FIBER","LINKS"):
        env.pop("RT_STUDIO_"+name,None)
    env.update(RT_STUDIO_NATIVE="1",RT_STUDIO_TIMING="1",RT_STUDIO_QUIET="1",RT_STUDIO_SCHEDULE="1")

    def trial(label, mode, frames=0, flow=False):
        opts=dict(env,RT_STUDIO_LOCAL=mode)
        if frames:
            opts["RT_STUDIO_FRAMES"]=str(frames)
        else:
            opts["RT_STUDIO_STAGES"]="1"
        if flow:
            opts["RT_STUDIO_FLOW"]="1" if args.force_flow or args.api=="vulkan" else "pressure"
        dest=args.out/(args.api+"-"+label)
        proc=subprocess.run([sys.executable,str(Path(__file__).with_name("studio_ab.py")),args.api,
            str(args.scene),str(dest),"--spp","12","--selectors","tree"],env=opts,
            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        dest.with_suffix(".log").write_text(proc.stdout,encoding="utf8")
        proc.check_returncode()
        lines=proc.stdout.splitlines()
        row=json.loads(lines[-1])
        if "studio_local="+mode not in lines:
            raise RuntimeError("inactive shadow variant")
        if not frames:
            row["depth"]=next([float(x) for x in l.split("=")[1].split(",")]
                              for l in lines if l.startswith("studio_bounces_ms="))
        print(label,mode,row["gpu_ms"],flush=True)
        row["split"]=any(l.startswith("studio_flow_ms=") for l in lines)
        return row

    start=time.monotonic()
    pilots=[trial("pilot"+str(i),m) for i,m in enumerate(("64","inline","inline","64"))]
    mask=candidate(pilots)
    mode="mask"+str(mask) if mask else "64"
    if mask:
        a=trial("check1",mode)
        b=trial("control","64")
        c=trial("check2",mode)
        if not accept(b,[a,c]) or b["sha256"]!=pilots[0]["sha256"]:
            mode="64"
    elapsed=time.monotonic()-start
    base=trial("baseline","64",args.frames)
    test=trial("adaptive",mode,args.frames,True)
    if base["sha256"]!=test["sha256"]:
        raise RuntimeError("resident image mismatch")
    print(json.dumps(dict(candidate=mask,validated=mode,calibration_seconds=elapsed,
        split=test["split"],resident_faster=test["gpu_ms"]<base["gpu_ms"],frames=args.frames)))


if __name__=="__main__":
    main()
