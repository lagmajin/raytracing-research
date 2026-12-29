"""Separate AS builds, identical warp shader. Rotate captures across six poses."""
import json
from pathlib import Path

import numpy as np

from room_beams import path
from room_shutter import native


def compare(room, refs):
    hashes = {v["offset"]: v["reference"] for v in refs}
    runs = []
    baseline = {}
    # Same path for timed launches. Rotate only short verification launches.
    for lean, i in [(False, 0), (True, 0), (True, 0), (False, 0)] + [(flag, j) for j in range(1, 6) for flag in (False, True)]:
        offsets = path[i:] + path[:i]
        row, image = native(room, "vulkan", "roomhq", len(path), offsets=offsets, still=True,
                        stereo=False, ray_only=True, variant="roomprofile", openings=True,
                        panels=True, fast_openings=True, tiles="warp", workers=2048,
                        room_lean=lean, stream=i == 0, batches=19 if not i else 1)
        if not lean and row["sha256"] != hashes[offsets[-1]]:
            raise RuntimeError((room, lean, offsets[-1], "HDR mismatch"))
        record = dict(lean=lean, final_pose=offsets[-1], sha256=row["sha256"])
        if not lean:
            baseline[i] = image
        else:
            delta = image.astype(np.float64) - baseline[i]
            if not np.isfinite(delta).all():
                raise ValueError("nonfinite pixel")
            record.update(raw_equal=row["sha256"] == hashes[offsets[-1]],
                          changed=int(np.any(delta != 0, axis=2).sum()),
                          mse=float(np.mean(delta**2)), peak=float(np.abs(delta).max()))
        if not i:
            t = np.array(row["view_ms"])[2*len(path):]
            record.update(as_ms=row["as_ms"], requested_as_bytes=row["requested_as_bytes"],
                          mean_ms=float(t.mean()), within=int((t <= 5).sum()), raw_ms=row["view_ms"])
        print(room, {k:v for k,v in record.items() if k not in ("raw_ms","sha256")}, flush=True)
        runs.append(record)
    return runs


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root/"room-connections-vulkan-check.json").read_text())
    result = {room: compare(room, refs[room]) for room in ("kitchen", "bathroom")}
    (root/"room-lean.json").write_text(json.dumps(result, indent=2)+"\n", newline="\n")
