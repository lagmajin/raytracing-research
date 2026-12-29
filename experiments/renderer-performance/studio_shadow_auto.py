"""Calibrate four shadow bounces with paired GPU timestamps, then render locally."""
import argparse
import hashlib
import tempfile
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

import studio_auto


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


def policy_key(args,env):
    # Key the effective child configuration, including the inline DXIL variant.
    profile=studio_auto.profile(args.api,args.scene,12,env)
    if profile is None:
        return None
    settings=sorted((k,v) for k,v in env.items() if k.startswith("RT_"))
    h=hashlib.sha256(json.dumps([profile.name,settings,args.frames,args.separate]).encode())
    files=[Path(__file__),Path(__file__).with_name("studio_ab.py")]
    if args.api=="dxr":
        for suffix in ("r7","l6","s4","s16"):
            files+=sorted(Path("build-hybrid-preview-dxr").glob("pathtrace.dxil.wave*."+suffix))
    for f in files:
        h.update(hashlib.sha256(f.read_bytes()).digest())
    return h.hexdigest()


VALID_MODES={"64"} | {"mask"+str(i)+suffix for i in range(16)
                      for suffix in ("",":lean",":32",":128")}


def cached(path,key):
    try:
        data=json.loads(path.read_text())
        if (key and data["key"]==key and 0<=time.time()-data["time"]<86400
            and data["mode"] in VALID_MODES
            and type(data["flow"]) is bool and isinstance(data["sha256"],str)):
            return data
    except (OSError,ValueError,KeyError,TypeError):
        pass
    return None


def stable_win(base,test):
    return (0<base["peak"]<=500 and 0<test["peak"]<=base["peak"]
            and 0<test["gpu_ms"]<.97*base["gpu_ms"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=("dxr","vulkan"))
    parser.add_argument("scene",type=Path)
    parser.add_argument("out",type=Path)
    parser.add_argument("--frames",type=int,default=10)
    parser.add_argument("--force-flow",action="store_true",help="also split idle DXR submissions for A/B")
    parser.add_argument("--refresh",action="store_true",help="repeat full calibration")
    parser.add_argument("--separate",choices=("64","lean","32","128"),default="64",
                        help="candidate for bounces that keep a separate shadow pass")
    parser.add_argument("--gate",type=Path,help="shared lock path for jobs targeting the same GPU")
    parser.add_argument("--slice-frames",type=int,choices=range(1,65),metavar="1..64",
                        help="Windows native GPU admission interval, in resident frames")
    parser.add_argument("--final-only",action="store_true",help="resolve only the last display image")
    args=parser.parse_args()
    if not 1<=args.frames<=64:
        parser.error("frames must be 1..64")
    args.out.mkdir(exist_ok=True,parents=True)
    env=os.environ.copy()
    if args.final_only:
        env["RT_STUDIO_FINAL_ONLY"]="1"
    if args.slice_frames:
        env["RT_STUDIO_SLICE"]=str(args.slice_frames)
    if "RT_STUDIO_SLICE" in env and (args.force_flow or args.gate or "RT_STUDIO_GATE" in env):
        parser.error("choose one of native slicing, forced flow or process admission")
    if args.gate:
        env["RT_STUDIO_GATE"]=str(args.gate.resolve())
    for name in ("STAGES","FRAMES","LOCAL","FLOW","PACE","GRAPH","BOUNCE","FIBER","LINKS"):
        env.pop("RT_STUDIO_"+name,None)
    env.update(RT_STUDIO_NATIVE="1",RT_STUDIO_TIMING="1",RT_STUDIO_QUIET="1",RT_STUDIO_SCHEDULE="1")

    env.pop("RT_STUDIO_LINEAR",None)

    def trial(label, mode, frames=0, flow=False):
        opts=dict(env,RT_STUDIO_LOCAL=mode)
        if frames:
            opts["RT_STUDIO_FRAMES"]=str(frames)
        else:
            opts["RT_STUDIO_STAGES"]="1"
        if flow and "RT_STUDIO_SLICE" not in opts:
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
        if frames:
            times=next(([float(v) for v in l.split("=")[1].split(",")]
                        for l in lines if l.startswith("studio_frames_ms=")),[row["gpu_ms"]])
            if len(times)!=frames or any(not math.isfinite(v) or v<=0 for v in times):
                raise RuntimeError("invalid resident frame timing")
            row["peak"]=max(times)
        if not frames:
            row["depth"]=next([float(x) for x in l.split("=")[1].split(",")]
                              for l in lines if l.startswith("studio_bounces_ms="))
        print(label,mode,row["gpu_ms"],flush=True)
        row["split"]=any(l.startswith("studio_flow_ms=") for l in lines)
        return row

    start=time.monotonic()
    try:
        key=None if args.force_flow else policy_key(args,env)
    except (OSError,subprocess.SubprocessError):
        key=None
    cache=args.out/(args.api+"-"+str(key)+".json")
    saved=None if args.refresh else cached(cache,key)
    if saved:
        lookup=time.monotonic()-start
        row=trial("reuse",saved["mode"],args.frames,saved["flow"])
        if row["sha256"]==saved["sha256"]:
            # A valid image arriving late is still useful. Recalibrating now
            # would add up to nine more competing jobs in the same burst.
            if row["peak"]>500:
                cache.unlink(missing_ok=True)
            print(json.dumps(dict(hit=True,peak_ms=row["peak"],expired=row["peak"]>500,validated=saved["mode"],calibration_seconds=lookup,
                split=row["split"],frames=args.frames,file=row["file"],gpu_ms=row["gpu_ms"])))
            return
        cache.unlink(missing_ok=True)
    pilots=[]
    for i,m in enumerate(("64","inline","inline","64")):
        pilot=trial("pilot"+str(i),m)
        if pilot["gpu_ms"]>500:
            # Do not train on a saturated GPU. Render the requested batch once.
            row=trial("pressure","64",args.frames)
            print(json.dumps(dict(hit=False,selected="64",deferred=True,peak_ms=row["peak"],
                                  file=row["file"],gpu_ms=row["gpu_ms"],frames=args.frames)))
            return
        pilots.append(pilot)
    mask=candidate(pilots)
    mode="mask"+str(mask) if mask else "64"
    if args.separate!="64" and mask!=15:
        mode=f"mask{mask}:{args.separate}"
    if mode!="64":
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
    # Retain a fused or split policy only after a resident win as well.
    win=stable_win(base,test)
    selected=test if win else base
    chosen=mode if win else "64"
    if key and selected["peak"]<=500:
        with tempfile.NamedTemporaryFile("w",dir=args.out,delete=False) as tmp:
            json.dump(dict(key=key,time=time.time(),mode=chosen,flow=win and test["split"],
                           sha256=selected["sha256"]),tmp)
        os.replace(tmp.name,cache)
    print(json.dumps(dict(hit=False,peak_ms=selected["peak"],selected=chosen,file=selected["file"],candidate=mask,validated=mode,calibration_seconds=elapsed,
        split=test["split"],resident_faster=test["gpu_ms"]<base["gpu_ms"],frames=args.frames)))


if __name__=="__main__":
    main()
