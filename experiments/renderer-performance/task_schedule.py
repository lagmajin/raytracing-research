"""Issue 77 fixed-camera CPU comparison. Pass executable and both .rt paths."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("exe", type=Path)
parser.add_argument("scenes", nargs="+", type=Path)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--width", type=int, default=640)
parser.add_argument("--tile", type=int, choices=[16,32], default=16)
parser.add_argument("--spp", type=int, default=2)
parser.add_argument("--workers", type=int, default=16)
parser.add_argument("--trials", type=int, default=5)
parser.add_argument("--modes", nargs="+", default=["dynamic", "assist", "history", "dynamic+assist+history"])
parser.add_argument("--paired", action="store_true", help="alternate against the original queue within each process")
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)
with (args.output/"runs.csv").open("w", newline="") as stream:
    writer = csv.writer(stream)
    writer.writerow(["scene","width","spp","workers","mode","assisted_rows","primary","bounce","shadow","sha256","cold_ms","resident_ms","control_ms","tile",
                     "p_workers","p_weighted_tiles","queue_claims","stolen_tiles","hybrid_available"])
    for src in args.scenes:
        # Keep the temporary descriptor beside its relative texture and mesh paths.
        text = src.read_text()
        width, height = map(int, re.search(r"(?m)^size (\d+) (\d+)", text).groups())
        scaled = re.sub(r"(?m)^size \d+ \d+", f"size {args.width} {round(height*args.width/width)}", text, count=1)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".rt", dir=src.parent, delete=False) as scene:
            scene.write(scaled)
        try:
            baseline = None
            for mode in (args.modes if args.paired else ["base", *args.modes]):
                frame = args.output / f"{src.stem}-{mode}.pfm"
                cmd = [args.exe, scene.name, frame, str(args.spp), "42", "4", "--workers", str(args.workers),
                       "--tile", str(args.tile), "--bvh8", "--compact8", "--avx2", "--resident", str(args.trials)]
                if args.paired:
                    cmd.append("--task-compare")
                if mode != "base":
                    cmd.extend("--task-"+name for name in mode.split("+"))
                log = subprocess.check_output(cmd, text=True)
                counts = re.search(r"primary=(\d+) bounce=(\d+) shadow=(\d+)", log).groups()
                digest = hashlib.sha256(frame.read_bytes()).hexdigest()
                data = json.loads(Path(str(frame)+".json").read_text())
                if baseline is None:
                    baseline = (counts,digest)
                    ref = statistics.median(data["resident_ms"])
                if (counts,digest) != baseline:
                    raise RuntimeError(f"output mismatch for {src} {mode}")
                times = data["resident_ms"]
                controls = data.get("task_control_ms", [])
                if args.paired:
                    ref = statistics.median(controls)
                median = statistics.median(times)
                writer.writerow([src.stem,args.width,args.spp,args.workers,mode,data["assisted_rows"],*counts,
                                 digest,data["first_draw_ms"],json.dumps(times),json.dumps(controls),args.tile,
                                 data["p_workers"],data["p_weighted_tiles"],data["queue_claims"],data["stolen_tiles"],data["hybrid_available"]])
                stream.flush()
                print(src.stem,mode,data["first_draw_ms"],ref,median,round(100*(1-median/ref),2),data["assisted_rows"],flush=True)
        finally:
            Path(scene.name).unlink()
