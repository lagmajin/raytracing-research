"""Check automatic walk against both forced paths and Mitsuba volpath."""
import json
from pathlib import Path
import random
import subprocess
import mitsuba as mi
import numpy as np
from reference import read_scene, read_pfm, mitsuba_scene, metrics

mi.set_variant("scalar_rgb")
root = Path("out/hetero")
rng = random.Random(33)
rows = []
for name in ("cloud", "half", "dense", "quarter"):
    grid = root/f"{name}.bin"
    if name in ("half", "quarter"):
        rho = np.zeros((33,33,33),dtype="<f4")
        rho[:, :, :(16 if name=="half" else 8)] = 1.25
        rho.tofile(grid)
        scene = read_scene("scenes/fog.rt")
        scene["density"] = rho
        ref = np.array(mi.render(mitsuba_scene(scene, mi, 8), spp=2048, seed=7412))
    else:
        ref = (read_pfm(root/f"{name}-6123.pfm")+read_pfm(root/f"{name}-7432.pfm"))/2
    for backend in ("rt_render", "rt_dxr"):
        for seed in range(310, 311 if backend=="rt_render" else 316):
            spp = 256 if seed==315 else 16
            modes = ["flat", "skip", "auto"]
            rng.shuffle(modes)
            images = []
            for mode in modes:
                dst = root/"walk.pfm"
                cmd = [f"build/{backend}", "scenes/fog.rt", dst, str(spp), str(seed), "8", "--density-grid", grid]
                subprocess.run(cmd+([] if mode=="skip" else ["--grid-"+mode]),check=True,stdout=subprocess.DEVNULL)
                stats = json.loads(Path(str(dst)+".json").read_text())
                if mode=="auto":
                    assert stats["grid_skip"] == (stats["empty_bricks"]>256)
                images.append(read_pfm(dst))
                rows.append(dict(scene=name, backend=backend, seed=seed, spp=spp, mode=mode,
                                 empty=stats["empty_bricks"], skip=stats["grid_skip"],
                                 ms=stats["gpu_dispatch_ms"] if backend=="rt_dxr" else stats["build_ms"]+stats["render_ms"],
                                 ref_error=metrics(images[-1],ref)["relative_rmse"]))
            for img in images[1:]:
                np.testing.assert_array_equal(images[0],img)
    for m in modes:
        group = [r for r in rows if r["scene"]==name and r["backend"]=="rt_dxr" and r["mode"]==m]
        print(name,m,group[-1]["empty"],np.median([r["ms"] for r in group[:-1]]),group[-1]["ref_error"],flush=True)
    Path("out/auto-grid.json").write_text(json.dumps(rows,indent=2)+"\n")
