"""Compare single BVH8, existing SIMD intervals and diagonal branch masks."""
import argparse
from pathlib import Path
import hashlib
import json
import statistics
import tempfile
import subprocess

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe",type=Path)
parser.add_argument("--root",type=Path,default=Path("out/interiors"))
parser.add_argument("--repeat",type=int,default=5)
parser.add_argument("--auto",action="store_true",help="also benchmark per-scene selection")
parser.add_argument("--faces",action="store_true",help="compare SIMD, box and triangle projections in temporary storage")
parser.add_argument("--once",action="store_true")
args=parser.parse_args()
modes={"base":[], "simd":["--interval8"], "branch":["--bvh-branch-mask"]}
if args.faces:
    del modes["base"]
    modes["faces"]=["--bvh-branch-faces"]
    temp=tempfile.TemporaryDirectory()
if args.auto: modes["auto"]=["--bvh-branch-auto"]
for room in ["bathroom","kitchen"]:
    d=args.root/room
    runs={mode:[] for mode in modes}
    digest=None
    for mode in list(modes)+([] if args.once else list(reversed(modes))):
        out=(Path(temp.name) if args.faces else d)/f"branch85-{mode}-{len(runs[mode])}.pfm"
        cmd=[args.exe,d/(room+".rt"),out,"1","42","4","--workers","16",
             "--tile","16","--single8","--bvh-lean","--resident",str(args.repeat),*modes[mode]]
        subprocess.run(cmd,stdout=subprocess.DEVNULL,check=True)
        data=json.loads(Path(str(out)+".json").read_text())
        h=hashlib.sha256(out.read_bytes()).hexdigest()
        if digest is not None and h!=digest:
            raise RuntimeError(f"image mismatch in {out}")
        digest=h
        if args.faces:
            keys=("packed_visits","box_tests","primitive_tests","branch_queries","branch_rejected",
                  "branch_bytes","branch_build_ms","custom_build_ms","resident_ms")
            print(json.dumps(dict(room=room,mode=mode,sha256=h,**{k:data[k] for k in keys})),flush=True)
            continue
        if mode=="auto":
            if not data["branch_auto"] or data["branch_probe_tiles"]==0:
                raise RuntimeError("expected automatic calibration on the room benchmark")
            if data["primary_rays"]!=1920*1080:
                raise RuntimeError("unexpected primary count including possible probe leakage")
            if not data["branch_mask"] and data["branch_bytes"]:
                raise RuntimeError("inactive slab storage retained")
            if not data["branch_probe_equal"]:
                raise RuntimeError("probe image mismatch")
            print(room,"selected",("branch" if data["branch_mask"] else "simd"),
                  *[data[k] for k in ("branch_probe_tiles","branch_probe_ratio","branch_probe_wins",
                                      "branch_build_ms","branch_probe_ms")],flush=True)
        runs[mode].extend(data["resident_ms"])
        print(room,mode,h[:12],*[data[k] for k in
              ["custom_build_ms","box_tests","primitive_tests","branch_bytes",
               "branch_queries","branch_rejected"]],statistics.median(data["resident_ms"]),flush=True)
    if not args.faces:
        print(room,{k:statistics.median(v) for k,v in runs.items()},flush=True)
if args.faces:
    temp.cleanup()
