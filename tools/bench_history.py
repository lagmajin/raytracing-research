import json
import random
import sys
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image
from reference import read_pfm

adaptive = "--adaptive" in sys.argv
root = Path("out/history")
def frames(name):
    return np.stack([read_pfm(root / f"{name}{i}.pfm") for i in range(6)]).astype(float)

ref = frames("ref")
rng = random.Random(19)
runs = []
for seed in range(31, 40):
    modes = [(0, 4), (1, 4), (2, 4), (2, 2)]
    modes += [(2, 3), (3, 2), (3, 3), (3, 1)] if adaptive else [(0, 8), (2, 3)]
    rng.shuffle(modes)
    images, stats = {}, {}
    for mode, spp in modes:
        key = f"{mode}-{spp}"
        data = subprocess.check_output(["build/rt_history", str(mode), str(spp), str(seed)], text=True)
        stats[key] = np.array([list(map(float, row.split())) for row in data.splitlines()])
        images[key] = frames("img")
    mask = frames("mask")[..., 0] > 0
    assert mask[1:].any() and not mask[0].any()
    for key in ("1-4", "2-4") + (("3-1", "3-2", "3-3") if adaptive else ()):
        assert np.array_equal(images[key][0], images["0-4"][0])
        assert np.all(stats[key][1:, 1] > 0)
        if key.startswith("3-"):
            assert np.array_equal(images[key][mask], images["0-4"][mask])
            assert np.array_equal(stats[key][:,1], stats["2-4"][:,1])
    for key, img in images.items():
        err = img-ref
        a = stats[key]
        runs.append(dict(seed=seed, mode=key, ms=a[:, 0].tolist(), reused=a[:, 1].tolist(),
                         history_bytes=int(a[0, 2]), reveal_pixels=int(mask.sum()),
                         mse=(err**2).mean(axis=(1,2,3)).tolist(),
                         reveal_mse=float(np.mean(err[mask]**2)),
                         delta_mse=float(np.mean(np.diff(err, axis=0)**2))))
    if seed == 31:
        keys = ("3-2", "3-3") if adaptive else ("1-4", "2-4")
        grid = np.vstack([np.hstack(row) for row in (ref, images["0-4"], images[keys[0]], images[keys[1]])])
        rgb = np.clip(grid, 0, 1)**(1/2.2)
        Image.fromarray(np.uint8(255*rgb)).resize((1152,768), Image.Resampling.NEAREST).save(root/("adaptive.png" if adaptive else "grid.png"))
Path("out/adaptive.json" if adaptive else "out/history.json").write_text(json.dumps(runs, indent=2)+"\n")
