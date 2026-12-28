"""Paired resident CPU runs. Pass two binaries and one or more .rt files."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("scenes", type=Path, nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    flags = "4 367 4 --sah --avx2 --compact8 --near-auto --workers 8 --tile 16 --resident 3".split()
    report = {"flags": flags, "scenes": {}}
    with tempfile.TemporaryDirectory(dir=args.output.parent) as folder:
        image = Path(folder) / "frame.pfm"
        for scene in args.scenes:
            key = str(scene)
            runs = []
            for mode in ("control", "candidate", "candidate", "control"):
                subprocess.run([getattr(args, mode).resolve(), scene, image, *flags],
                               stdout=subprocess.DEVNULL, check=True)
                data = json.loads(Path(str(image) + ".json").read_text())
                timings = data["resident_ms"]
                assert len(timings) == 3 and min(timings) > 0
                runs.append(dict(mode=mode, ms=timings, build_ms=data["build_ms"],
                                 sha256=hashlib.sha256(image.read_bytes()).hexdigest()))
            times = {m: median(t for r in runs if r["mode"] == m for t in r["ms"])
                     for m in ("control", "candidate")}
            same = len({r["sha256"] for r in runs}) == 1
            print(scene, times, "identical", same, flush=True)
            report["scenes"][key] = dict(runs=runs, median_ms=times, identical=same)
            args.output.write_text(json.dumps(report, indent=2) + "\n")
            if not same:
                raise RuntimeError("PFM mismatch")

if __name__ == "__main__":
    main()
