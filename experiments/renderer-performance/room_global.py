"""Compare resident secondary queue with the monolithic Vulkan shader."""
import argparse
import json
from pathlib import Path
import numpy as np
from room_beams import path
from room_shutter import native


def paired_stats(row):
    # Preserve the two opposite submission orders within each block.
    a = np.array(row["reference_ms"][2:]).reshape(-1, 2)
    b = np.array(row["batch_ms"][2:-1]).reshape(-1, 2)
    order = np.array(row["order"][2:]).reshape(-1, 2)
    if not (a.shape == b.shape == order.shape and np.all(order.sum(axis=1)==1)
            and np.all(a>0) and np.all(b>0)):
        raise ValueError("bad timing blocks")
    ratio = np.sqrt(np.prod(b/a, axis=1))
    # Frozen pilot: do not chase a persistent slowdown with a moving mean.
    # Flag load changes for review without removing slow observations.
    initial = np.median(a[:2])
    flags = np.flatnonzero(np.abs(a.mean(axis=1)/initial-1) > .10)
    return dict(load_blocks=flags.tolist(), base_ms=float(np.median(a)), candidate_ms=float(np.median(b)),
                ratio=float(np.median(ratio)), ratio_quartiles=np.percentile(ratio,[25,75]).tolist(),
                p95=float(np.percentile(b,95)), within=int((b<=5).sum()),
                base_range=[float(a.min()),float(a.max())])


def run(room, refs, wide=False, repeat=False, tiles=None, workers=1024):
    hashes = {v["offset"]:v["reference"] for v in refs}
    results = []
    for i in range(1 if repeat else len(path)):
        offsets = path[i:] + path[:i]
        row,_ = native(room,"vulkan","roomhq",len(path),offsets=offsets,still=True,
                       stereo=False,ray_only=True,variant="roomprofile",openings=True,
                       panels=True,fast_openings=True,global_room=not wide and not tiles,wide=wide,tiles=tiles,workers=workers,paired=i==0,
                       batches=35 if i==0 else 1,stats=i==1)
        row["match"] = row["sha256"] == hashes[offsets[-1]]
        if not i:
            row["paired"]=paired_stats(row)
            if tiles in ("warp","direct","cluster","duo"):
                row.update(reference_workers=1024, candidate_workers=workers)
        results.append(row)
        print(room,i,row["match"],row.get("paired"),flush=True)
        if not row["match"]:
            break
    if not results[-1]["match"]:
        raise RuntimeError(f"{room}: HDR mismatch")
    return results[0] if repeat else results


if __name__=="__main__":
    root=Path("docs/measurements")
    refs=json.loads((root/"room-connections-vulkan-check.json").read_text())
    parser = argparse.ArgumentParser(description=__doc__)
    modes=parser.add_mutually_exclusive_group()
    modes.add_argument("--wide", action="store_true")
    modes.add_argument("--tiles", choices=["auto","persist","chunk","direct","warp","cluster","duo"])
    parser.add_argument("--repeat", action="store_true", help="reverse room order, final pose only")
    parser.add_argument("--workers",type=int,default=1024)
    args = parser.parse_args()
    if args.workers != 1024 and args.tiles not in ("warp","direct","cluster","duo"):
        parser.error("--workers requires warp, direct, cluster or duo")
    rooms = ("bathroom","kitchen") if args.repeat else ("kitchen","bathroom")
    data = {room:run(room, refs[room], args.wide, args.repeat, args.tiles,args.workers) for room in rooms}
    name = "room-wide" if args.wide else "room-global"
    if args.tiles:
        name="room-tiles-"+args.tiles
    if args.workers != 1024:
        name += f"-{args.workers}"
    if args.repeat:
        name += "-repeat"
    (root/(name+".json")).write_text(json.dumps(data,indent=2)+"\n",newline="\n")
