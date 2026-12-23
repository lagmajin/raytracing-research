"""Single-frame DXR test. Prepare two independent references as in docs/direct-budget.md."""
import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/direct_budget_refs")
a, b = (read_pfm(root/f"cornell_{suffix}.pfm").astype(float) for suffix in ("ref", "ref2"))
out = Path("out/dxr_shadow.pfm")
rows = []
rng = random.Random(53)


def sweep(seeds, cases):
    for seed in seeds:
        rng.shuffle(cases)
        imgs = {}
        for mode, spp in cases:
            flags = []
            if mode == "budget":
                flags = ["--direct-budget", ".01"]
            elif mode.startswith("q"):
                flags = ["--shadow-roulette", mode[1:]]
            subprocess.run(["build/rt_dxr", "scenes/cornell.rt", out, str(spp), str(seed), "8", *flags],
                           check=True, stdout=subprocess.DEVNULL)
            data = json.loads(Path(str(out)+".json").read_text())
            img = read_pfm(out).astype(float)
            assert np.isfinite(img).all() and data["stats_enabled"]
            imgs[mode, spp] = img
            rows.append(dict(mode=mode, seed=seed, spp=spp, ms=data["gpu_dispatch_ms"],
                             mse=float(np.mean((img-a)*(img-b))), shadows=data["shadow_rays"],
                             bounce=data["bounce_rays"], bound=data["max_pixel_omitted_bound"]))
        for row in rows[-len(cases):]:
            if row["spp"] != 64 or ("base", 64) not in imgs:
                continue
            diff = imgs[row["mode"], 64]-imgs["base", 64]
            row.update(delta=float(diff.mean()), max_abs=float(abs(diff).max()))
            if row["mode"] == "budget":
                assert row["max_abs"] <= row["bound"]+2e-5 and row["bound"] <= .01002
        if ("base", 64) in imgs:
            assert len({r["bounce"] for r in rows[-len(cases):] if r["spp"] == 64}) == 1


def metrics(mode, spp, tune=False):
    group = [r for r in rows if r["mode"] == mode and r["spp"] == spp and (r["seed"] < 700)==tune]
    return np.median([r["ms"] for r in group]), np.mean([r["mse"] for r in group]), np.mean([r["shadows"] for r in group])


candidates = ["q0.02", "q0.1", "q0.5"]
sweep(range(601, 604), [(m, 64) for m in candidates])
chosen = min(candidates, key=lambda m: np.prod(metrics(m, 64, True)[:2]))
print("tuning", [(m, metrics(m, 64, True)) for m in candidates], flush=True)
sweep(range(701, 710), [("base", 64)]+[(m, s) for m in ("budget", chosen) for s in (32, 64, 128)])
Path("out/dxr_shadow.json").write_text(json.dumps(rows, indent=2)+"\n")
t, e, count = metrics("base", 64)
print("base", t, e, count)
for mode in ("budget", chosen):
    points = [metrics(mode, s) for s in (32, 64, 128)]
    print(mode, points)
    times, errors, _ = np.array(points).T
    if np.all(np.diff(times)>0) and times[0]<=t<=times[-1]:
        print("equal-time MSE", np.interp(t, times, errors))
    if np.all(np.diff(errors)<0) and errors[-1]<=e<=errors[0]:
        print("equal-MSE ms", np.interp(e, errors[::-1], times[::-1]))
