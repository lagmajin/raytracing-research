"""Subdivide the same five walls, keeping the physical scene and reference fixed."""
import argparse
import json
import random
import subprocess
from pathlib import Path
import numpy as np
from reference import read_pfm

parser = argparse.ArgumentParser()
parser.add_argument("--morton", action="store_true")
parser.add_argument("--auto", action="store_true")
args = parser.parse_args()
auto = args.auto
spatial = args.morton or auto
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
    if spatial:
        order = path.read_text().splitlines()
        shuffled = [line for line in order if line.startswith("quad ")]
        random.Random(17).shuffle(shuffled)
        scrambled = root/"scrambled.rt"
        scrambled.write_text("\n".join([line for line in order if not line.startswith("quad ")]+shuffled)+"\n")
        for seed in range(801,806):
            cases = ["row", "auto_row", "auto_scrambled", "morton"] if auto else ["row", "scrambled", "morton"]
            rng.shuffle(cases)
            images = {}
            for mode in cases:
                dst = root/"spatial.pfm"
                cmd = ["build-agility/rt_dxr_agility", path if mode in ("row","auto_row") else scrambled,
                       dst, "64", str(seed), "8", "--clustered"]
                if mode.startswith("auto_"):
                    cmd.append("--cluster-auto")
                subprocess.run(cmd+(["--morton"] if mode=="morton" else []), check=True, stdout=subprocess.DEVNULL)
                s = json.loads(Path(str(dst)+".json").read_text())
                assert s["cluster_count"] == (5*n*n+42)//42
                img = images[mode] = read_pfm(dst)
                rows.append(dict(n=n, mode=mode, mse=float(np.mean((img-ref[0])*(img-ref[1]))), **s))
            for r in rows[-len(cases):]:
                r["rmse_vs_row"] = float(np.sqrt(np.mean((images[r["mode"]]-images["row"])**2)))
                assert r["rmse_vs_row"]<.001
        for mode in cases:
            group = [r for r in rows if r["n"]==n and r["mode"]==mode]
            print(n, mode, [round(float(np.median([r[k] for r in group])),4)
                            for k in ("gpu_as_build_ms", "gpu_dispatch_ms", "morton_ms")], flush=True)
        Path("out/cluster-auto.json" if auto else "out/morton.json").write_text(json.dumps(rows,indent=2)+"\n")
        continue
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
