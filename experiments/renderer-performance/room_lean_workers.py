"""Follow-up screen for larger resident worker pools, on the same lean BLAS policy."""
import json
from pathlib import Path
import numpy as np
from room_beams import path
from room_shutter import native


def sample(room, workers, digest):
    row, _ = native(room, "vulkan", "roomhq", len(path), offsets=path, still=True,
                    stereo=False, ray_only=True, variant="roomprofile", openings=True,
                    panels=True, fast_openings=True, tiles="warp", workers=workers,
                    room_lean=True, stream=True, batches=19)
    if row["sha256"] != digest:
        raise RuntimeError((room, workers, "changed lean HDR"))
    t = np.asarray(row["view_ms"])[12:]
    print(room, workers, t.mean(), np.percentile(t, 95), (t <= 5).sum(), flush=True)
    return dict(workers=workers, raw_ms=row["view_ms"], sha256=digest)


if __name__ == "__main__":
    root = Path("docs/measurements")
    data = json.loads((root/"room-lean.json").read_text())
    result = {}
    for room in data:
        digest = data[room][1]["sha256"]
        result[room] = [sample(room, w, digest) for w in (2048, 4096, 4096, 2048)]
    (root/"room-lean-workers.json").write_text(json.dumps(result, indent=2)+"\n", newline="\n")
