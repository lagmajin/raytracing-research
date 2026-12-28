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
args = parser.parse_args()
with (args.root/"bvh.csv").open("w", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["scene","mode","workers","spp","build_ms","median_ms","primary_quads",
                     "quad_nodes","quad_boxes","box_tests","packed_groups","sha256","resident_ms"])
    for name in ("bathroom", "kitchen"):
        root = args.root/name
        reference = None
        for mode in ("base", "local", "quad", "both"):
            frame = root/(mode+".pfm")
            cmd = [args.exe,root/(name+".rt"),frame,str(args.spp),"42","4","--workers",str(args.workers),
                   "--tile","16","--single8","--resident",str(args.runs)]
            if mode in ("local", "both"):
                cmd.append("--bvh-local")
            if mode in ("quad", "both"):
                cmd.append("--primary-quad")
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            digest = hashlib.sha256(frame.read_bytes()).hexdigest()
            result = (digest, *(data[k] for k in ("box_tests", "primitive_tests", "primary_rays",
                                                   "bounce_rays", "shadow_rays")))
            elapsed = median(data["resident_ms"])
            if reference is None:
                reference, base = result, elapsed
            if reference != result:
                raise RuntimeError(f"{name} {mode} mismatched {reference} {result}")
            stats = [data[k] for k in ("primary_quads","quad_nodes","quad_boxes","box_tests","packed_groups")]
            writer.writerow([name,mode,args.workers,args.spp,data["build_ms"],elapsed,
                             *stats,digest,json.dumps(data["resident_ms"])])
            stream.flush()
            print(name,mode,elapsed,round(100*(1-elapsed/base),2),stats,flush=True)
