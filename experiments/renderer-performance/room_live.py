"""Six-pose quality gate before resident Vulkan pipeline selection."""
from pathlib import Path
import json
import numpy as np
from room_shutter import native
from room_beams import path


def run(room, refs):
    hashes = {v["offset"]: v["reference"] for v in refs}

    def measure(i=0, **options):
        offsets = path[i:] + path[:i]
        r, _ = native(room, "vulkan", "roomhq", len(path), offsets=offsets, still=True,
                      stereo=False, ray_only=True, variant="roomprofile", openings=True,
                      panels=True, fast_openings=True, **options)
        r["match"] = r["sha256"] == hashes[offsets[-1]]
        print(room, options, r["match"], np.median(r.get("batch_ms",[r["ms"]])), flush=True)
        return r

    result = {}
    for overlap in (False, True):
        result["area" if overlap else "median"] = measure(spatial=65536, overlap=overlap, batches=35)
    wave = measure(wave=True, paired=True, batches=35)
    result["wave"] = wave
    if wave["match"]:
        result["checks"] = [measure(i, wave=True) for i in range(1,len(path))]
        if all(r["match"] for r in result["checks"]):
            result["live"] = measure(wave=True, paired=True, live=True, batches=65)
            if not result["live"]["match"]:
                raise RuntimeError("resident selection changed HDR")
    return result


if __name__ == "__main__":
    root = Path("docs/measurements")
    refs = json.loads((root/"room-connections-vulkan-check.json").read_text())
    data = {name:run(name, refs[name]) for name in ("kitchen","bathroom")}
    (root/"room-live.json").write_text(json.dumps(data,indent=2)+"\n",newline="\n")
