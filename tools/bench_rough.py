"""Matched seeds, single scatter Mitsuba reference and compensated furnace check."""
import json
import sys
smooth="--smooth" in sys.argv
tag="smooth" if smooth else "rough"
import random
import subprocess
from pathlib import Path
import numpy as np
import mitsuba as mi
from reference import read_scene, mitsuba_scene, read_pfm, metrics
from fit_energy import energy

mi.set_variant("scalar_rgb")
root = Path("out/rough")
root.mkdir(parents=True, exist_ok=True)
base = Path("scenes/ggx1.rt").read_text()
rng = random.Random(391)
rows = []
modes = ["ggx", "ggxms", "ggxauto"]
for a in ((.125,.183,.24) if smooth else (.25,.53,.875)):
    paths = {}
    for mode in modes:
        path = paths[mode] = root/f"{mode}-{a}.rt"
        path.write_text("\n".join(s.replace("ggx1", mode)+f" {a}" if "ggx1" in s else s
                                  for s in base.splitlines())+"\n")
    ref = np.array(mi.render(mitsuba_scene(read_scene(paths["ggx"]), mi, 8), spp=2048, seed=175))
    for exe, count in [("rt_dxr", 7), ("rt_render", 2)]:
        for seed in range(37, 37+count):
            images = {}
            for mode in rng.sample(modes, 3):
                out = root/f"{exe}-{mode}-{a}.pfm"
                subprocess.run(["build/"+exe, paths[mode], out, "256", str(seed), "8"],
                               check=True, stdout=subprocess.DEVNULL)
                images[mode] = read_pfm(out)
                assert np.isfinite(images[mode]).all() and images[mode].min()>=0
                row = dict(alpha=a, exe=exe, mode=mode, seed=seed)
                if exe=="rt_dxr":
                    meta = json.loads(Path(str(out)+".json").read_text())
                    row.update(ms=meta["gpu_dispatch_ms"], fits=meta["ggx_fits"][:1], gpu=meta["adapter"])
                rows.append(row)
            for r in rows[-3:]:
                img = images[r["mode"]]
                r["vs_single_mi"] = metrics(img, ref)["relative_rmse"]
                r["vs_ms"] = metrics(img, images["ggxms"])["relative_rmse"]
                r["roi_mean"] = float(img[34:52,17:48].mean())
                if r["mode"]=="ggx":
                    assert r["vs_single_mi"]<.12
                if r["mode"]=="ggxauto":
                    assert r["vs_ms"]<.01
    for mode in modes:
        group = [r for r in rows if r["alpha"]==a and r["mode"]==mode and "ms" in r]
        print(a,mode,np.median([r["ms"] for r in group]),np.mean([r["vs_single_mi"] for r in group]),
              np.mean([r["vs_ms"] for r in group]),group[0]["fits"],flush=True)
    Path(f"out/{tag}.json").write_text(json.dumps(rows, indent=2)+"\n")
