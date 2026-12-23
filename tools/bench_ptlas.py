"""Compare a translated sphere instance in a fresh TLAS and an in-place PTLAS."""
from pathlib import Path
import json
import random
import subprocess
import mitsuba as mi
import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene, metrics

mi.set_variant("scalar_rgb")
path = Path("scenes/cornell.rt")
dst = Path("out/moving.pfm")
rows = []
rng = random.Random(239)
for dx in (-.125, .0625, .125):
    scene = read_scene(path)
    for shape, _, values in scene["shapes"]:
        if shape == "sphere":
            values[0] += dx
    ref = np.array(mi.render(mitsuba_scene(scene, mi, 8), spp=2048, seed=2026))
    for seed in range(311, 314):
        cases = ["tlas", "ptlas", "both"]
        rng.shuffle(cases)
        images = {}
        for mode in cases:
            args = ["build-agility/rt_dxr_agility", path, dst, "256", str(seed), "8",
                    "--move-spheres", str(dx)]
            if mode != "tlas":
                args.append("--ptlas")
            if mode == "both":
                args.append("--clustered")
            subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
            row = json.loads(Path(str(dst)+".json").read_text())
            assert row["ptlas"] == (mode != "tlas") and (row["cluster_count"]>0) == (mode=="both")
            images[mode] = read_pfm(dst)
            row.update(mode=mode, ref_error=metrics(images[mode], ref)["relative_rmse"])
            rows.append(row)
        for row in rows[-3:]:
            row["vs_tlas"] = metrics(images[row["mode"]], images["tlas"])["relative_rmse"]
            assert row["vs_tlas"] < .001 and row["ref_error"] < .1, row
Path("out/ptlas.json").write_text(json.dumps(rows, indent=2)+"\n")
for mode in cases:
    group = [r for r in rows if r["mode"]==mode]
    print(mode, [np.median([r[k] for r in group]).item() for k in ("gpu_as_build_ms","gpu_update_ms","gpu_dispatch_ms","ref_error")],
          max(r["vs_tlas"] for r in group))
