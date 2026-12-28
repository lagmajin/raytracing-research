"""Uncached lateral motion. Compare every raw HDR buffer with an archived full trace."""
import json
from pathlib import Path

import numpy as np

from room_beams import path
from room_shutter import native


def run(room, refs):
    hashes = {r["offset"]: r["reference"] for r in refs}
    result = dict(views=[])
    for i in range(len(path)):
        offsets = path[i:] + path[:i]
        r, _ = native(room, "vulkan", "roomhq", len(path), offsets=offsets, still=True,
                      stereo=False, ray_only=True, variant="roomprofile", openings=True,
                      panels=True, fast_openings=True, paired=i == 0, batches=35 if i == 0 else 1)
        if hashes[offsets[-1]] != r["sha256"]:
            raise RuntimeError((room, offsets[-1], r["sha256"]))
        result["views"].append(dict(offset=offsets[-1], sha256=r["sha256"]))
        if i:
            continue
        a = np.array(r["reference_ms"][2:])
        b = np.array(r["batch_ms"][2:-1])
        order = np.array(r["order"][2:])
        if not (len(a) == len(b) == len(order) == 32 and np.all(a > 0) and np.all(b > 0)
                and np.count_nonzero(order) == 16):
            raise RuntimeError("incomplete or unbalanced pairs")
        result.update(reference_ms=a.tolist(), candidate_ms=b.tolist(), reference_first=order.tolist(),
                      panel_build_ms=r["panel_build_ms"], baseline=float(np.median(a)),
                      median=float(np.median(b)), saved=float(1-np.median(b/a)),
                      p95=float(np.percentile(b, 95)), within=int((b <= 5).sum()),
                      gain_ms_by_order=[float(np.mean((a-b)[order == j])) for j in (0, 1)])
        print(room, result["baseline"], result["median"], result["saved"], flush=True)
    return result


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root / "room-connections-vulkan-check.json").read_text())
    data = {room: run(room, refs[room]) for room in ("kitchen", "bathroom")}
    (root / "room-fast.json").write_text(json.dumps(data, indent=2)+"\n", newline="\n")
