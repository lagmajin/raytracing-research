from pathlib import Path

import mitsuba as mi
import numpy as np
from reference import read_scene, mitsuba_scene, write_pfm

mi.set_variant("scalar_rgb")
root = Path("out/multilight")
root.mkdir(exist_ok=True, parents=True)
base = Path("scenes/cornell.rt").read_text()
for i in range(6):
    levels = [12]*4 if i < 3 else [3, 12 if i == 5 else 3, 12, 12]
    materials = [f"material l{k} light {v} {v} {v}" for k,v in enumerate(levels)]
    lamps = [f"quad l{k} {x} 1.98 {z}  0.3 0 0  0 0 0.3"
             for k,(x,z) in enumerate(((-.6,-.55),(-.6,.25),(.3,-.55),(.3,.25)))]
    scene = base.replace("material lamp light 12 12 12", "\n".join(materials))
    scene = scene.replace("quad lamp -0.325 1.98 -0.325  0.65 0 0  0 0 0.65", "\n".join(lamps))
    path = root / f"{i}.rt"
    path.write_text(scene)
    world = mitsuba_scene(read_scene(path), mi, 8)
    write_pfm(root / f"ref{i}.pfm", np.array(mi.render(world, spp=1024, seed=9200+i)))
