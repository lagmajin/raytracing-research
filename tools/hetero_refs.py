"""Generate nodal density (ZYX) and independent Mitsuba volpath references."""
from pathlib import Path
import mitsuba as mi
import numpy as np
from reference import read_scene, mitsuba_scene, write_pfm

mi.set_variant("scalar_rgb")
root = Path("out/hetero")
root.mkdir(parents=True, exist_ok=True)
z, y, x = np.mgrid[0:33, 0:33, 0:33]
for name, rho in [
    ("cloud", 6*np.maximum(0, 1-((x-12)**2+(y-18)**2+(z-23)**2)/64)
              + 4*np.maximum(0, 1-((x-22)**2+(y-13)**2+(z-13)**2)/36)),
    ("dense", .25 + (x+2*y+3*z)/192),
]:
    rho = rho.astype("<f4")
    rho.tofile(root/f"{name}.bin")
    scene = read_scene("scenes/fog.rt")
    scene["density"] = rho
    world = mitsuba_scene(scene, mi, 8)
    for seed in (6123, 7432):
        img = np.array(mi.render(world, spp=1024, seed=seed))
        write_pfm(root/f"{name}-{seed}.pfm", img)
        print(name, seed, img.mean(), flush=True)
