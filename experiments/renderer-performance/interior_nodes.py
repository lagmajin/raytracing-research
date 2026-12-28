"""Compare the previous Release binary to the reduced stride, with and without prefetch."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("previous", type=Path)
parser.add_argument("current", type=Path)
parser.add_argument("--root", type=Path, default=Path("out/interiors"))
args = parser.parse_args()
with (args.root/"nodes.csv").open("w", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["scene","mode","node_bytes","node_count","sha256","median_ms","resident_ms"])
    for name in ("bathroom", "kitchen"):
        root = args.root/name
        reference = None
        modes = ["previous", "compact", "prefetch"]
        samples = {mode: [] for mode in modes}
        for mode in modes + modes[::-1]:
            frame = root/("nodes-"+mode+".pfm")
            exe = args.previous if mode == "previous" else args.current
            cmd = [exe, root/(name+".rt"), frame, "1", "42", "4", "--workers", "16",
                   "--tile", "16", "--single8", "--bvh-lean", "--resident", "4"]
            if mode == "prefetch":
                cmd.append("--bvh-prefetch")
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            digest = hashlib.sha256(frame.read_bytes()).hexdigest()
            result = (digest, *(data[k] for k in ("box_tests", "primitive_tests", "primary_rays",
                                                  "bounce_rays", "shadow_rays", "packed_count")))
            if reference is None:
                reference = result
            if result != reference:
                raise RuntimeError(f"{name} {mode} differs from previous")
            if mode != "previous" and bool(data["bvh_prefetch"]) != (mode == "prefetch"):
                raise RuntimeError("unexpected traversal mode")
            samples[mode].extend(data["resident_ms"])
            if len(samples[mode]) == 8:
                row = [name, mode, data.get("compact_node_bytes",256), data["packed_count"],
                       digest, median(samples[mode]), json.dumps(samples[mode])]
                writer.writerow(row)
                f.flush()
                print(name, mode, row[3], row[5], flush=True)
