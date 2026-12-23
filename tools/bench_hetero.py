"""CPU grid path-tracing comparison after hetero_refs.py."""
import json
import random
import subprocess
from pathlib import Path
import numpy as np
from reference import read_pfm

root = Path("out/hetero")
rng = random.Random(312)
rows = []
for name in ("cloud", "dense"):
    a, b = [read_pfm(root/f"{name}-{s}.pfm").astype(float) for s in (6123, 7432)]
    for seed in range(510, 517):
        modes = [False, True]
        rng.shuffle(modes)
        images = {}
        for skip in modes:
            out = root/f"{name}-{seed}-{int(skip)}.pfm"
            args = ["build/rt_render", "scenes/fog.rt", out, "16", str(seed), "8",
                    "--density-grid", root/f"{name}.bin"]
            subprocess.run(args+([] if skip else ["--grid-flat"]), check=True, stdout=subprocess.DEVNULL)
            img = images[skip] = read_pfm(out).astype(float)
            stats = json.loads(Path(str(out)+".json").read_text())
            assert stats["medium_scatters"]>0 and np.isfinite(img).all()
            rows.append(dict(name=name, skip=skip, seed=seed, mse=float(((img-a)*(img-b)).mean()),
                             mean=float(img.mean()), ref_mean=float(((a+b)/2).mean()),
                             **{k: stats[k] for k in ("build_ms", "render_ms", "grid_cells",
                                                      "grid_jumps", "medium_scatters")}))
        np.testing.assert_array_equal(images[True], images[False])
    for skip in (False, True):
        group = [r for r in rows if r["name"] == name and r["skip"]==skip]
        print(name, skip, np.median([r["build_ms"]+r["render_ms"] for r in group]),
              {k: np.mean([r[k] for r in group]).item() for k in ("grid_cells","grid_jumps","mse","mean","ref_mean")}, flush=True)
Path("out/hetero.json").write_text(json.dumps(rows, indent=2)+"\n")
