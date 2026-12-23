"""No fallback: compare legacy AS and DXR 2.0 CLAS with the same Agility binary."""
from pathlib import Path
import random
import json
import subprocess

import numpy as np
from reference import read_pfm

root = Path("out")
ref = [read_pfm(root/"direct_budget_refs"/f"cornell_{s}.pfm").astype(float) for s in ("ref", "ref2")]
rng = random.Random(8)
rows = []
for seed in range(801, 810):
    modes = [False, True]
    rng.shuffle(modes)
    imgs = {}
    for cluster in modes:
        p = root/"clas.pfm"
        cmd = ["build-agility/rt_dxr_agility", "scenes/cornell.rt", p, "64", str(seed), "8"]
        subprocess.run(cmd+(["--clustered"] if cluster else []), check=True, stdout=subprocess.DEVNULL)
        row = json.loads(Path(str(p)+".json").read_text())
        assert (row["cluster_count"]>0) == cluster
        img = imgs[cluster] = read_pfm(p).astype(float)
        row["mse"] = float(np.mean((img-ref[0])*(img-ref[1])))
        rows.append(row)
    diff = abs(imgs[True]-imgs[False])
    rows[-1]["paired_max"] = float(diff.max())
    rows[-1]["paired_mae"] = float(diff.mean())
Path("out/clas.json").write_text(json.dumps(rows, indent=2)+"\n")
for mode in (False, True):
    r = [x for x in rows if bool(x["cluster_count"]) == mode]
    print(mode, np.median([x["gpu_as_build_ms"] for x in r]), np.median([x["gpu_dispatch_ms"] for x in r]),
          np.median([x["gpu_as_build_ms"]+x["gpu_dispatch_ms"] for x in r]), np.mean([x["mse"] for x in r]))
print(max(x.get("paired_max",0) for x in rows))
