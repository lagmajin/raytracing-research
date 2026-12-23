"""Subdivide the same five walls, keeping the physical scene and reference fixed."""
import json
import random
import subprocess
from pathlib import Path
import numpy as np
from reference import read_pfm

root = Path("out")
ref = [read_pfm(root/"direct_budget_refs"/f"cornell_{s}.pfm") for s in ("ref","ref2")]
rng = random.Random(382)
rows = []
for n in (16, 64, 128):
    path = root/"subdiv.rt"
    with path.open("w") as f:
        for line in Path("scenes/cornell.rt").read_text().splitlines():
            if not line.startswith("quad ") or line.startswith("quad lamp"):
                print(line, file=f)
                continue
            tokens = line.split()
            p, u, v = np.array(tokens[2:], float).reshape(3, 3)
            u, v = u/n, v/n
            for y in range(n):
                for x in range(n):
                    print("quad", tokens[1], *(p+x*u+y*v), *u, *v, file=f)
    for seed in range(801, 808):
        cases = [False, True]
        rng.shuffle(cases)
        pair = []
        for cluster in cases:
            dst = root/"big.pfm"
            args = ["build-agility/rt_dxr_agility", path, dst, "64", str(seed), "8"]
            subprocess.run(args+(["--clustered"] if cluster else []), check=True, stdout=subprocess.DEVNULL)
            s = json.loads(Path(str(dst)+".json").read_text())
            assert s["cluster_count"] == ((5*n*n+42)//42 if cluster else 0)
            img = read_pfm(dst)
            assert np.isfinite(img).all()
            pair.append(img)
            rows.append(dict(subdivision=n, triangles=10*n*n+2,
                             mse=float(np.mean((img-ref[0])*(img-ref[1]))), **s))
        rows[-1]["paired_rmse"] = float(np.sqrt(np.mean((pair[0]-pair[1])**2)))
    for mode in (False,True):
        group = [r for r in rows if r["subdivision"]==n and bool(r["cluster_count"])==mode]
        print(n, mode, group[0]["cluster_count"], np.median([r["gpu_as_build_ms"] for r in group]),
              np.median([r["gpu_dispatch_ms"] for r in group]),
              np.median([r["gpu_dispatch_ms"]+r["gpu_as_build_ms"] for r in group]),
              np.mean([r["mse"] for r in group]), flush=True)
    Path("out/large-clas.json").write_text(json.dumps(rows,indent=2)+"\n")
