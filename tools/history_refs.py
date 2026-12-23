from pathlib import Path
import mitsuba as mi
import numpy as np
from reference import read_scene, mitsuba_scene, write_pfm

mi.set_variant("scalar_rgb")
root = Path("out/history")
root.mkdir(exist_ok=True, parents=True)
base = Path("scenes/cornell.rt").read_text()
for i in range(6):
    x = (i-2.5)*0.03
    scene = base.replace("camera 0 1 4.3  0 1 0", f"camera {x} 1 4.3  {x} 1 0")
    scene += f"\nsphere red {(i-2.5)*0.16} 1.05 0.65 0.24\n"
    path = root / f"{i}.rt"
    path.write_text(scene)
    world = mitsuba_scene(read_scene(path), mi, 8)
    image = np.array(mi.render(world, spp=1024, seed=8700+i))
    write_pfm(root / f"ref{i}.pfm", image)
    print(i, image.mean(), flush=True)
