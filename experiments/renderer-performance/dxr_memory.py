"""Isolate resident memory placement and initialization, with reversed order."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import time

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe", type=Path)
parser.add_argument("--root", type=Path, default=Path("out/interiors"))
args = parser.parse_args()
with (args.root/"dxr-memory.csv").open("w", newline="") as output:
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["room", "mode", "process_100_frames_ms", "dispatch_ms", "wall_ms", "sha256"])
    for room in ("bathroom", "kitchen"):
        d = args.root/room
        reference = None
        for mode in ("baseline","resident","resident","baseline"):
            f = d/("dxr-"+mode+".pfm")
            cmd = [args.exe, d/(room+".rt"), f, "1", "42", "4", "--compact-mesh", "--no-stats"]
            if mode == "resident":
                cmd += ["--local-scene", "--pipeline-setup"]
            start = time.perf_counter()
            proc = subprocess.run(cmd+["--resident","100"], check=True, stdout=subprocess.PIPE)
            total = 1000*(time.perf_counter()-start)
            a = json.loads(Path(str(f)+".json").read_text())
            digest = hashlib.sha256(f.read_bytes()).hexdigest()
            if reference is None:
                reference = digest
            if digest != reference:
                raise RuntimeError("PFM mismatch")
            gpu, wall = zip(*a["resident_ms"])
            row = [room,mode,round(total,2),round(statistics.mean(gpu),4),round(statistics.mean(wall),4),digest]
            writer.writerow(row)
            output.flush()
            print(*row[:-1],flush=True)
