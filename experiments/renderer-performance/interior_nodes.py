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
parser.add_argument("--grid", action="store_true", help="test 128-byte nodes and history hints")
args = parser.parse_args()
with (args.root/("grid.csv" if args.grid else "nodes.csv")).open("w", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["scene","mode","node_bytes","node_count","sha256","median_ms","resident_ms",
                     "box_tests","primitive_tests","issued","skipped"])
    for name in ("bathroom", "kitchen"):
        root = args.root/name
        reference = None
        modes = ["previous", "grid", "history"] if args.grid else ["previous", "compact", "prefetch"]
        samples = {mode: [] for mode in modes}
        for mode in modes + modes[::-1]:
            frame = root/(("grid-" if args.grid else "nodes-")+mode+".pfm")
            exe = args.previous if mode == "previous" else args.current
            cmd = [exe, root/(name+".rt"), frame, "1", "42", "4", "--workers", "16",
                   "--tile", "16", "--single8", "--bvh-lean", "--resident", "4"]
            if args.grid and mode != "previous":
                cmd.append("--bvh-grid8")
            if mode == "history":
                cmd.append("--bvh-history")
            if mode == "prefetch":
                cmd.append("--bvh-prefetch")
            subprocess.run(cmd, check=True, stdout=subprocess.PIPE)
            data = json.loads(Path(str(frame)+".json").read_text())
            digest = hashlib.sha256(frame.read_bytes()).hexdigest()
            result = (digest, *(data[k] for k in ("box_tests", "primitive_tests", "primary_rays",
                                                  "bounce_rays", "shadow_rays", "packed_count")))
            if args.grid:
                # Conservative grid boxes can admit additional candidates.
                result = (digest, *result[3:])
            if reference is None:
                reference = result
            if result != reference:
                raise RuntimeError(f"{name} {mode} differs from previous")
            if mode != "previous" and bool(data["bvh_prefetch"]) != (mode in ("prefetch", "history")):
                raise RuntimeError("unexpected traversal mode")
            samples[mode].extend(data["resident_ms"])
            if len(samples[mode]) == 8:
                row = [name, mode, data.get("compact_node_bytes",256), data["packed_count"],
                       digest, median(samples[mode]), json.dumps(samples[mode]),
                       data["box_tests"], data["primitive_tests"], data.get("prefetch_issued", 0),
                       data.get("prefetch_skipped", 0)]
                writer.writerow(row)
                f.flush()
                print(name, mode, row[3], row[5], flush=True)
