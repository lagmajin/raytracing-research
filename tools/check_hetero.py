"""Higher-spp reference comparison. Run after hetero_refs.py."""
import json
from pathlib import Path
import subprocess
import numpy as np
from reference import read_pfm

root = Path("out/hetero")
rows = []
for name in ("cloud", "dense"):
    a, b = [read_pfm(root/f"{name}-{s}.pfm").astype(float) for s in (6123, 7432)]
    p = root/f"{name}-256.pfm"
    subprocess.run(["build/rt_render", "scenes/fog.rt", p, "256", "1793", "8",
                    "--density-grid", root/f"{name}.bin"], check=True)
    img = read_pfm(p).astype(float)
    ref = (a+b)/2
    rows.append(dict(scene=name, mse=float(((img-a)*(img-b)).mean()),
                     rel_rmse=float(np.sqrt(((img-ref)**2).mean()/(ref**2).mean())),
                     mean=float(img.mean()), ref_mean=float(ref.mean())))
print(rows)
Path("out/hetero_quality.json").write_text(json.dumps(rows, indent=2)+"\n")
