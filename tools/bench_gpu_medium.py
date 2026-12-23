"""Compare hierarchical and flat GPU walks to two independent volpath references."""
import json
import random
import subprocess
from pathlib import Path
import numpy as np
from reference import metrics, read_pfm

root = Path("out/hetero")
rng = random.Random(312)
rows = []
for name in ("cloud", "dense"):
    a,b = [read_pfm(root/f"{name}-{s}.pfm") for s in (6123, 7432)]
    for seed in range(510, 518):
        spp = 256 if seed==517 else 16
        images = {}
        modes = [False, True]
        rng.shuffle(modes)
        for skip in modes:
            out = root/f"dxr-{name}-{seed}-{int(skip)}.pfm"
            args = ["build/rt_dxr", "scenes/fog.rt", out, str(spp), str(seed), "8",
                    "--density-grid", root/f"{name}.bin"]
            subprocess.run(args+([] if skip else ["--grid-flat"]), check=True, stdout=subprocess.DEVNULL)
            img = images[skip] = read_pfm(out)
            stats = json.loads(Path(str(out)+".json").read_text())
            assert stats["grid"] and stats["grid_skip"]==skip and np.isfinite(img).all()
            rows.append(dict(name=name, skip=skip, seed=seed, spp=spp,
                             mse=float(((img-a)*(img-b)).mean()), mean=float(img.mean()),
                             relative_rmse=metrics(img,(a+b)/2)["relative_rmse"],
                             ms=stats["gpu_dispatch_ms"], shadow=stats["shadow_rays"]))
        rows[-1]["paired_max"] = float(abs(images[True]-images[False]).max())
        np.testing.assert_allclose(images[True], images[False], atol=1e-5, rtol=1e-5)
    for skip in (False, True):
        group = [r for r in rows if r["name"]==name and r["skip"]==skip]
        print(name, skip, np.median([r["ms"] for r in group[:-1]]), group[-1], flush=True)
Path("out/gpu-medium.json").write_text(json.dumps(rows, indent=2)+"\n")
