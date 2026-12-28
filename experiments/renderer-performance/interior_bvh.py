"""Compare the new interior pair, holding camera, ray sequence and BVH builder fixed."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe", type=Path)
parser.add_argument("--root", type=Path, default=Path("out/interiors"))
parser.add_argument("--workers", type=int, default=16)
parser.add_argument("--spp", type=int, default=1)
parser.add_argument("--runs", type=int, default=5)
group = parser.add_mutually_exclusive_group()
group.add_argument("--lean", action="store_true", help="compare lean against hot with identical packet settings")
group.add_argument("--paired", action="store_true", help="compare hot leaves and adaptive packets against clustered BVH8")
args = parser.parse_args()
modes = ("local", "hot", "auto", "adaptive", "forced") if args.paired else ("base", "local", "quad", "both")
filename = "paired-bvh.csv" if args.paired else "bvh.csv"
if args.lean:
    modes = ("lean", "lean-auto")
    filename = "lean-bvh.csv"
with (args.root/filename).open("w", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["scene","mode","workers","spp","build_ms","median_ms","primary_quads",
                     "quad_nodes","quad_boxes","box_tests","packed_groups","sha256","resident_ms",
                     "control_ms","leaf_cache_bytes","quad_bypass","quad_saved_groups"])
    for name in ("bathroom", "kitchen"):
        root = args.root/name
        reference = None
        for mode in modes:
            frame = root/(mode+".pfm")
            cmd = [args.exe,root/(name+".rt"),frame,str(args.spp),"42","4","--workers",str(args.workers),
                   "--tile","16","--single8","--resident",str(args.runs)]
            if mode in ("local", "both"):
                cmd.append("--bvh-local")
            if mode in ("quad", "both", "forced"):
                cmd.append("--primary-quad")
            if args.lean:
                cmd += ["--bvh-lean", "--bvh-compare"]
                if mode == "lean-auto":
                    cmd.append("--quad-auto")
            if args.paired and mode != "local":
                cmd += ["--bvh-compare", "--bvh-local"]
                if mode in ("hot", "adaptive"):
                    cmd.append("--bvh-hot")
                if mode in ("auto", "adaptive"):
                    cmd.append("--quad-auto")
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            digest = hashlib.sha256(frame.read_bytes()).hexdigest()
            result = (digest, *(data[k] for k in ("box_tests", "primitive_tests", "primary_rays",
                                                   "bounce_rays", "shadow_rays")))
            elapsed = median(data["resident_ms"])
            if reference is None:
                reference, base = result, elapsed
            controls = data.get("bvh_control_ms", [])
            if controls:
                base = median(controls)
            if reference != result:
                raise RuntimeError(f"{name} {mode} mismatched {reference} {result}")
            stats = [data[k] for k in ("primary_quads","quad_nodes","quad_boxes","box_tests","packed_groups")]
            writer.writerow([name,mode,args.workers,args.spp,data["build_ms"],elapsed,
                             *stats,digest,json.dumps(data["resident_ms"]),json.dumps(controls),
                             data.get("leaf_cache_bytes",0),data.get("quad_bypass",0),data.get("quad_saved_groups",0)])
            stream.flush()
            print(name,mode,base,elapsed,round(100*(1-elapsed/base),2),stats,flush=True)
