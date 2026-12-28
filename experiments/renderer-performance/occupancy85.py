"""Issue 85: compare resident single-ray BVH8 with identical leaf layout."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import time

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe",type=Path)
parser.add_argument("--root",type=Path,default=Path("out/interiors"))
parser.add_argument("--repeat",type=int,default=5)
args=parser.parse_args()
for room in ["bathroom","kitchen"]:
    d=args.root/room
    runs=[[],[]]
    digest=None
    for enabled in [0,1,1,0]:
        out=d/f"occupancy-{enabled}-{len(runs[enabled])}.pfm"
        cmd=[args.exe,d/(room+".rt"),out,"1","42","4","--workers","16",
             "--tile","16","--single8","--bvh-lean","--resident",str(args.repeat)]
        if enabled:
            cmd.append("--bvh-occupancy")
        start=time.perf_counter()
        subprocess.run(cmd,stdout=subprocess.DEVNULL,check=True)
        elapsed=time.perf_counter()-start
        data=json.loads(Path(str(out)+".json").read_text())
        h=hashlib.sha256(out.read_bytes()).hexdigest()
        if digest is not None and h!=digest:
            raise RuntimeError(f"image mismatch in {out}")
        digest=h
        runs[enabled].extend(data["resident_ms"])
        print(room,enabled,h[:12],round(elapsed,3),*[data[k] for k in
              ["custom_build_ms","box_tests","primitive_tests","occupancy_bytes",
               "occupancy_queries","occupancy_rejected"]],median(data["resident_ms"]),flush=True)
    baseline,masked=map(median,runs)
    print(room,baseline,masked,"speedup",baseline/masked,flush=True)
