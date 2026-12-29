"""Compare compact copies against ordinary fast-trace BLAS without changing traversal code."""
import json
from pathlib import Path
import numpy as np
from room_beams import path
from room_shutter import native


def check(room, refs):
    expected = {r["offset"]: r["reference"] for r in refs}
    results = []
    for compact, i in [(False,0), (True,0), (True,0), (False,0)] + [(True,j) for j in range(1,len(path))]:
        poses = path[i:] + path[:i]
        row, _ = native(room, "vulkan", "roomhq", len(path), offsets=poses, still=True,
                        stereo=False, ray_only=True, variant="roomprofile", openings=True,
                        panels=True, fast_openings=True, tiles="warp", workers=4096,
                        room_compact=compact, stream=i==0, batches=19 if not i else 1)
        if row["sha256"] != expected[poses[-1]]:
            raise RuntimeError((room, compact, poses[-1], "HDR mismatch"))
        item = dict(compact=compact, pose=poses[-1], sha256=row["sha256"])
        if not i:
            times = np.asarray(row["view_ms"])[12:]
            item.update(as_ms=row["as_ms"], bytes=row["requested_as_bytes"],
                        mean_ms=float(times.mean()), within=int((times<=5).sum()))
        print(room, item, flush=True)
        if not i:
            item["raw_ms"] = row["view_ms"]
        results.append(item)
    return results


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root/"room-connections-vulkan-check.json").read_text())
    data = {r:check(r,refs[r]) for r in ("kitchen","bathroom")}
    (root/"room-compact.json").write_text(json.dumps(data,indent=2)+"\n",newline="\n")
