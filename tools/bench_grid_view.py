"""A held-out pair with the same brick count, different visibility."""
import json
import random
import subprocess
from pathlib import Path
import mitsuba as mi
import numpy as np
from reference import read_scene, read_pfm, mitsuba_scene, metrics

mi.set_variant("scalar_rgb")
root = Path("out/view-grid")
root.mkdir(exist_ok=True, parents=True)
scene = root/"view.rt"
scene.write_text(Path("scenes/fog.rt").read_text().replace("0 1 0  32","0 1 0  18"))
rng = random.Random(42)
rows = []
for name in ("sides", "center"):
    rho = np.zeros((33,33,33),dtype="<f4")
    if name=="center":
        rho[:,:,9:24]=1.25
    else:
        rho[:,:,:8]=1.25
        rho[:,:,25:]=1.25
    grid = root/f"{name}.bin"
    rho.tofile(grid)
    model = read_scene(scene)
    model["density"] = rho
    ref = np.array(mi.render(mitsuba_scene(model, mi, 8), spp=1024, seed=7031))
    for backend in ("rt_render","rt_dxr"):
        for seed in range(331,332 if backend=="rt_render" else 337):
            spp = 256 if seed==336 else 16
            cases = ["auto", "view", "skip"]
            rng.shuffle(cases)
            imgs = []
            for mode in cases:
                dst = root/"grid.pfm"
                cmd = ["build/"+backend, scene, dst, str(spp), str(seed), "8","--density-grid",grid]
                subprocess.run(cmd+([] if mode=="skip" else ["--grid-"+mode]),check=True,stdout=subprocess.DEVNULL)
                s = json.loads(Path(str(dst)+".json").read_text())
                assert s["empty_bricks"]==256
                imgs.append(read_pfm(dst))
                rows.append(dict(scene=name, backend=backend, mode=mode, seed=seed, spp=spp,
                                 skip=s["grid_skip"], view_empty=s["view_empty"],
                                 ms=s["gpu_dispatch_ms"] if backend=="rt_dxr" else s["build_ms"]+s["render_ms"],
                                 error=metrics(imgs[-1],ref)["relative_rmse"]))
            for img in imgs[1:]:
                np.testing.assert_array_equal(imgs[0],img)
    for mode in cases:
        r=[x for x in rows if x["scene"]==name and x["mode"]==mode and x["backend"]=="rt_dxr"]
        print(name,mode,r[-1]["view_empty"],np.median([x["ms"] for x in r[:-1]]),r[-1]["error"],flush=True)
    Path("out/view-grid.json").write_text(json.dumps(rows,indent=2)+"\n")
