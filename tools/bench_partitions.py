"""Static room plus a square lattice of repeated spheres. Rebuild versus partial writes."""
import argparse
import json
import random
import subprocess
from pathlib import Path

import mitsuba as mi
import numpy as np
from reference import read_scene, read_pfm, mitsuba_scene, metrics, write_pfm

parser = argparse.ArgumentParser()
parser.add_argument("--refine", action="store_true")
refine = parser.parse_args().refine
mi.set_variant("scalar_rgb")
root = Path("out/partitions")
root.mkdir(exist_ok=True, parents=True)
base = [s for s in Path("scenes/cornell.rt").read_text().splitlines() if not s.startswith("sphere")]
rng = random.Random(91)
rows = []
for n in ((256,) if refine else (64, 128, 256)):
    path = root/f"{n}.rt"
    path.write_text("\n".join(base+[f"sphere blue 0 1 0 {0.625/n}"])+"\n")
    dx = .5/n
    for changed in ((96, 128, 160, 192) if refine else (1, n//4, n)):
        scene = read_scene(path)
        scene["sphere_grid"] = (n, changed, dx)
        ref = np.array(mi.render(mitsuba_scene(scene, mi, 8), spp=512, seed=940))
        write_pfm(root/f"ref-{n}-{changed}.pfm", ref)
        for seed in range(421,426):
            cases = [True, False]
            rng.shuffle(cases)
            pair = []
            for partial in cases:
                dst = root/"result.pfm"
                args = ["build-agility/rt_dxr_agility", path, dst, "64", str(seed), "8",
                        "--sphere-grid", str(n), str(changed), "--move-spheres", str(dx)]
                subprocess.run(args+(["--ptlas"] if partial else []), check=True, stdout=subprocess.DEVNULL)
                s = json.loads(Path(str(dst)+".json").read_text())
                assert s["instances"]==1+n*n and s["changed"]==changed*n and s["ptlas"]==partial
                img = read_pfm(dst)
                pair.append(img)
                e = metrics(img, ref)["relative_rmse"]
                assert np.isfinite(e) and e<.25, e
                rows.append(dict(n=n, moved_rows=changed, ref_error=e, **s))
            diff = metrics(*pair)["relative_rmse"]
            rows[-1]["paired_error"] = diff
            assert diff<.001, diff
        batch = rows[-10:]
        print(n, changed, [round(np.median([r["gpu_update_ms"] for r in batch if r["ptlas"]==p]),5)
                           for p in (False, True)], np.mean([r["ref_error"] for r in batch]), flush=True)
        Path("out/partition-refine.json" if refine else "out/partition-sweep.json").write_text(json.dumps(rows,indent=2)+"\n")
