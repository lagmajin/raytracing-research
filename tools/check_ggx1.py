"""Unit-Fresnel, separable Smith GGX at alpha=1. Compare explicit BSDF and images."""
from pathlib import Path
import json
import subprocess

import mitsuba as mi
import numpy as np
from reference import read_pfm, metrics, read_scene, mitsuba_scene, write_pfm

mi.set_variant("scalar_rgb")
scene = Path("scenes/ggx1.rt")
root = Path("out")
ref = np.array(mi.render(mitsuba_scene(read_scene(scene),mi,8), spp=2048, seed=175))
write_pfm(root/"ggx1.pfm",ref)
bsdf = mi.load_dict(dict(type="roughconductor", material="none", distribution="ggx", alpha=1.))
ctx, si = mi.BSDFContext(), mi.SurfaceInteraction3f()
t,w = np.polynomial.legendre.leggauss(64)
result = dict(furnace=[], renders=[])
for angle in (0, 17, 45, 60, 80, 85, 89):
    v = np.cos(np.radians(angle))
    si.wi = [np.sqrt(1-v*v),0,v]
    exact = 2*(1-np.log(2))/(1+v)
    total = 0
    worst = 0
    for l, weight in zip((t+1)/2,w/2):
        for phi in np.arange(16)*np.pi/8:
            r = np.sqrt(1-l*l)
            x = float(bsdf.eval(ctx,si,[r*np.cos(phi),r*np.sin(phi),l])[0])
            total += 2*np.pi*weight*x/16
            worst = max(worst,abs(x-l/(np.pi*(1+l)*(1+v))))
    print(angle,exact,total,worst,flush=True)
    result["furnace"].append(dict(angle=angle, exact=exact, mitsuba=total, max_eval=worst))
    assert abs(total-exact)<1e-5 and worst<1e-5
for exe in ("rt_render","rt_dxr"):
    for seed in (37,38,39):
        out = root/f"ggx-{exe}-{seed}.pfm"
        subprocess.run(["build/"+exe,scene,out,"256",str(seed),"8"],check=True,stdout=subprocess.DEVNULL)
        img=read_pfm(out)
        assert np.isfinite(img).all()
        roi = np.s_[34:52,17:48]
        errors = dict(full=metrics(img,ref)["relative_rmse"], region=metrics(img[roi],ref[roi])["relative_rmse"])
        print(exe,seed,errors,flush=True)
        result["renders"].append(dict(exe=exe, seed=seed, **errors))
Path("out/ggx1.json").write_text(json.dumps(result,indent=2)+"\n")
