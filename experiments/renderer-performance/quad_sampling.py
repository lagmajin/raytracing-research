"""Compare projected-area splitting to uniform quad sampling from the repo root."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import numpy as np

sys.path.insert(0, "tools")
from pfm import read_pfm

BASE = """size 80 56
camera 0 .45 2  0 0 0  0 1 0  50
material white diffuse .7 .7 .7
material lamp light 3 3 3
quad white -5 0 5  10 0 0  0 0 -10
"""
LAMPS = {"near": "quad lamp -1.2 .62 -.7  2.4 0 0  0 0 1.4",
         "horizon": "quad lamp -1.2 -.35 -.7  2.4 1.5 0  0 0 1.4",
         "oblique": "quad lamp -1.2 .12 -.7  2.4 1.5 0  0 0 1.4"}


def render(scene, path, spp, seed, mode):
    cmd = [sys.argv[1], scene, path, str(spp), str(seed), "2", "--workers", "1",
           "--resident", "3" if spp == 4 else "1"]
    subprocess.run(cmd + ([mode] if mode else []), check=True, stdout=subprocess.DEVNULL)
    return read_pfm(path), json.loads(Path(str(path)+".json").read_text())["resident_ms"]


def compare(folder, name):
    scene = Path("scenes/cornell.rt")
    if name in LAMPS:
        scene = folder / (name+".rt")
        scene.write_text(BASE + LAMPS[name] + "\n")
    path = folder / "test.pfm"
    ref, _ = render(scene, path, 512, 914, "")
    results = {"": [], "--projected-quad": [], "--projected-quad-horizon": []}
    for i in range(8):
        for mode in list(results)[::1 if i%2 else -1]:
            results[mode].append(render(scene, path, 4, 42+i, mode))
    for mode, records in results.items():
        images = np.stack([x for x, _ in records])
        ms = float(np.median([t for _, times in records for t in times[1:]]))
        var = float(images.var(axis=0, ddof=1).mean())
        print(json.dumps(dict(scene=name, mode=mode or "uniform", ms=ms,
                              mse=float(np.mean((images-ref)**2)), variance=var,
                              variance_ms=var*ms, mean_delta=float((images-ref).mean()))))


with tempfile.TemporaryDirectory() as tmp:
    for case in (sys.argv[2:] or [*LAMPS, "cornell"]):
        compare(Path(tmp), case)
