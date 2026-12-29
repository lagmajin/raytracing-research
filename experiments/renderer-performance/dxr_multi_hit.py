"""Run inline DXR probes on triangle-only room exports. Requires NumPy."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import numpy as np


def measure(exe, scene, image, mode):
    subprocess.run([exe, scene, image, "1", "101", "6", "--compact-mesh",
                    "--no-stats", "--resident", "35", "--probe", str(mode)],
                   stdout=subprocess.DEVNULL, check=True)
    info = json.loads(image.with_suffix(".pfm.json").read_text())
    times = [row[0] for row in info["resident_ms"][3:]]
    with image.open("rb") as f:
        if f.readline().strip() != b"PF":
            raise ValueError("expected RGB PFM")
        w, h = map(int, f.readline().split())
        if float(f.readline()) != -1:
            raise ValueError("expected little-endian PFM")
        rgb = np.fromfile(f, dtype="<f4").reshape(h*w, 3)
    count = rgb[:, 0]
    if len(times) != 32 or not np.isfinite(rgb).all() or count.max() >= 16777215 or not count.sum():
        raise ValueError("invalid probe or pass cap exceeded")
    return rgb, dict(scene=scene.parent.name, mode=mode, events=int(count.sum()),
                     peak=int(count.max()), build_ms=info["gpu_as_build_ms"], gpu_ms=times)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        for scene in map(Path, sys.argv[2:]):
            ref = None
            for mode in (12, 11, 13, 14, 15, 15, 14, 13, 11, 12):
                rgb, row = measure(sys.argv[1], scene, Path(tmp)/"hits.pfm", mode)
                if ref is None:
                    ref = rgb
                row["different"] = int(np.any(rgb != ref, axis=1).sum())
                row["count_diff"] = int((rgb[:, 0] != ref[:, 0]).sum())
                print(json.dumps(row), flush=True)
