"""Keep changed instance count fixed while dispersing writes across partitions."""
from pathlib import Path
import json
import sys
import random
import subprocess
import numpy as np
import mitsuba as mi
from reference import read_scene, mitsuba_scene, metrics, read_pfm

mi.set_variant("scalar_rgb")
root = Path("out/partitions")
root.mkdir(exist_ok=True, parents=True)
path = root/"spread.rt"
base = [s for s in Path("scenes/cornell.rt").read_text().splitlines() if not s.startswith("sphere")]
path.write_text("\n".join(base+["sphere blue 0 1 0 0.00244140625"])+"\n")
rng = random.Random(235)
rows = []
contact = "--contact" in sys.argv
dx = (.5 if contact else .375)/256
for moved in (4, 64, 128, 160, 192):
    refs = {}
    for spread in (False, True):
        scene = read_scene(path)
        scene.update(spread=spread, sphere_grid=(256, moved, dx))
        refs[spread] = np.array(mi.render(mitsuba_scene(scene, mi, 8), spp=512, seed=943))
    for seed in range(461,466):
        cases = [(s,p) for s in refs for p in (False,True)]
        rng.shuffle(cases)
        images = {}
        for spread, ptlas in cases:
            out = root/"cross.pfm"
            args = ["build-agility/rt_dxr_agility", path, out, "64", str(seed), "8",
                    "--sphere-grid", "256", str(moved), "--move-spheres", str(dx)]
            if spread:
                args.append("--spread")
            if ptlas:
                args.append("--ptlas")
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
            s = json.loads(Path(str(out)+".json").read_text())
            assert s["changed"]==256*moved and s["partitions_touched"]==(1024 if spread else moved*4)
            img = images[spread, ptlas] = read_pfm(out)
            error = metrics(img, refs[spread])["relative_rmse"]
            assert error < .2
            rows.append(dict(moved=moved, error=error, **s))
        for spread in refs:
            a,b = images[spread,False],images[spread,True]
            diff = abs(a-b)
            for row in rows[-4:]:
                if row["spread"] == spread:
                    row.update(max_abs=float(diff.max()), changed_pixels=int(np.any(diff>0,axis=2).sum()),
                               pair_rmse=float(np.sqrt(np.mean(diff**2))))
    for spread in refs:
        t,u = [np.array([r["gpu_update_ms"] for r in rows if r["moved"]==moved and
                         r["spread"]==spread and r["ptlas"]==p]) for p in (False,True)]
        print(moved,spread,np.median(t),np.median(u),sum(u<t),flush=True)
    Path("out/contact.json" if contact else "out/spread.json").write_text(json.dumps(rows,indent=2)+"\n")
