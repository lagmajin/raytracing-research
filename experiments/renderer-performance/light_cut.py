"""CPU stochastic light cuts vs the full tree on generated 400-light scenes."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, "tools")
from make_lights import make_scene
from pfm import read_pfm


def run(scene, path, ratio, seed, spp):
    cmd = [sys.argv[1], scene, path, str(spp), str(seed), "3", "--workers", "1",
           "--light-sampling", "tree", "--resident", "1" if spp>4 else "3"]
    if ratio:
        cmd += ["--light-cut", str(ratio)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    stats = json.loads(Path(str(path)+".json").read_text())
    return read_pfm(path), stats["resident_ms"], stats["light_weight_evaluations"]


def compare(folder, pattern):
    scene, path = folder/"input.rt", folder/"test.pfm"
    scene.write_text(make_scene(20, pattern))
    ref = run(scene, path, 0, 771, 256)[0]
    rows = {ratio: [] for ratio in (0, .1, .25, .5)}
    for seed in range(42, 50):
        for ratio in list(rows)[::1 if seed%2 else -1]:
            rows[ratio].append(run(scene, path, ratio, seed, 4))
    for ratio, records in rows.items():
        values = np.stack([x for x, _, _ in records])
        ms = float(np.median([t for _, times, _ in records for t in times[1:]]))
        variance = float(values.var(axis=0, ddof=1).mean())
        print(json.dumps(dict(scene=pattern, ratio=ratio, ms=ms,
                              scores=float(np.mean([n for _, _, n in records])),
                              mse=float(((values-ref)**2).mean()), variance_ms=variance*ms,
                              max_error=float(np.abs(values-ref).max()))), flush=True)


with tempfile.TemporaryDirectory() as tmp:
    for name in ("uniform", "graded", "occluded"):
        compare(Path(tmp), name)
