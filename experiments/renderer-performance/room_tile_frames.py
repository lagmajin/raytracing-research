"""Measure individual GPU frames without a host wait between poses."""
import json
from pathlib import Path

import numpy as np

from room_beams import path
from room_shutter import native


def run(room, mode, digest, workers=1024, sweep=False, cycles=16):
    row, _ = native(room, "vulkan", "roomhq", len(path), offsets=path, still=True,
                    stereo=False, ray_only=True, variant="roomprofile", openings=True,
                    panels=True, fast_openings=True, tiles=mode, stream=True, batches=27 if sweep else cycles+3,
                    workers=workers, worker_sweep=sweep)
    if row["sha256"] != digest:
        raise RuntimeError((room, mode, "final pose changed"))
    # Discard only the first two complete sweeps.
    times = np.array(row["view_ms"]).reshape(-1, len(path))[2:]
    if sweep:
        order = np.tile([256,512,1024,2048,2048,1024,512,256],3)
        summary = {}
        for n in sorted(set(order.tolist())):
            x = times[order==n]
            summary[n] = dict(mean_ms=float(x.mean()),median_ms=float(np.median(x)),
                              p95_ms=float(np.percentile(x,95)),within=int((x<=5).sum()))
        print(room, summary, flush=True)
        return dict(summary=summary, order=order.tolist(), raw_ms=row["view_ms"], sha256=digest)
    summary = dict(mean_ms=float(times.mean()), median_ms=float(np.median(times)),
                   p95_ms=float(np.percentile(times, 95)), worst_ms=float(times.max()),
                   within=int((times <= 5).sum()), view_means=times.mean(axis=0).tolist())
    print(room, mode, summary, flush=True)
    return dict(summary=summary, raw_ms=row["view_ms"], sha256=digest)


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root/"room-connections-vulkan-check.json").read_text())
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=["persist","direct","warp","cluster","duo"],default="persist")
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--workers", type=int, default=1024)
    parser.add_argument("--cycles",type=int,choices=range(1,30),default=16)
    parser.add_argument("--runs",type=int,choices=range(1,9),default=2)
    args=parser.parse_args()
    if args.sweep and args.cycles!=16:
        parser.error("sweep has a fixed schedule")
    data = {}
    for room in ("kitchen", "bathroom"):
        digest = next(v["reference"] for v in refs[room] if v["offset"] == path[-1])
        data[room] = [run(room, args.mode, digest, args.workers, args.sweep,args.cycles) for _ in range(args.runs)]
    suffix="-sweep" if args.sweep else "" if args.workers==1024 else f"-{args.workers}"
    if args.cycles!=16:
        suffix+=f"-{args.cycles}cycles"
    if args.runs!=2:
        suffix+=f"-{args.runs}runs"
    if args.mode!="persist":
        suffix="-"+args.mode+suffix
    (root/f"room-tile-frames{suffix}.json").write_text(json.dumps(data, indent=2)+"\n", newline="\n")
