"""Compare raw primary and bounce primitive IDs plus ordered shadow outcomes."""
import json
import tempfile
from pathlib import Path
import numpy as np
from room_beams import path
from room_shutter import native


def hits(room, policy, target):
    native(room, "vulkan", "roomhq", len(path), offsets=path, still=True, stereo=False,
           ray_only=True, variant="roomprofile", openings=True, panels=True,
           fast_openings=True, tiles="warp", workers=2048, room_lean=policy=="lean", room_compact=policy=="compact",
           hit_audit=True, capture=target)
    return np.load(target)


if __name__ == "__main__":
    result = {}
    with tempfile.TemporaryDirectory() as tmp:
        for room in ("kitchen","bathroom"):
            target = Path(tmp)/"audit.npy"
            a = hits(room, "normal", target)
            assert np.max(a[:,:,0]) > 1 and np.max(a[:,:,1]) > 1
            result[room] = {}
            for policy in ("lean", "compact"):
                b = hits(room, policy, target)
                p,s,v = np.moveaxis(a!=b,2,0)
                result[room][policy] = dict(primary=int(p.sum()), secondary_same_primary=int((~p&s).sum()),
                                            visibility_same_ids=int((~p&~s&v).sum()))
                print(room, policy, result[room][policy], flush=True)
                if policy=="compact" and np.any(a!=b):
                    raise RuntimeError("compacted traversal diverged")
    Path("docs/measurements/room-hit-audit.json").write_text(json.dumps(result,indent=2)+"\n", newline="\n")
