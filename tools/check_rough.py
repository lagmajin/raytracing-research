"""Compare independent Mitsuba hemispherical quadrature with the deployed fits."""
import json
import sys
smooth="--smooth" in sys.argv
tag="smooth" if smooth else "rough"
from pathlib import Path
import numpy as np
import mitsuba as mi
from fit_energy import energy

mi.set_variant("scalar_rgb")
rows=json.loads(Path(f"out/{tag}.json").read_text())
ctx,si=mi.BSDFContext(),mi.SurfaceInteraction3f()
l,w=np.polynomial.legendre.leggauss(256 if smooth else 96)
l=(1+l)/2
phi=(np.arange(1024 if smooth else 256)+.5)*np.pi/(512 if smooth else 128)
dirs=[[mi.Vector3f(x,y,z) for x,y in zip(np.sqrt(1-z*z)*np.cos(phi),
       np.sqrt(1-z*z)*np.sin(phi))] for z in l]
results=[]
for a in ((.125,.183,.24) if smooth else (.25,.53,.875)):
    bsdf=mi.load_dict(dict(type="roughconductor", material="none", distribution="ggx", alpha=a))
    v=np.array([.15,.35,.55,.85,1.])
    values=[]
    for t in v:
        si.wi=[np.sqrt(1-t*t),0,t]
        values.append(np.pi*np.dot(w,[np.mean([bsdf.eval(ctx,si,d)[0] for d in ring]) for ring in dirs]))
    diff=max(abs(energy(a,v)-values))
    assert diff<.0002, diff
    for mode in ("ggxms","ggxauto"):
        fit=next(r["fits"][0] for r in rows if r["alpha"]==a and r["mode"]==mode and "ms" in r)
        E=lambda x:np.polynomial.polynomial.polyval(2.8*x/(x+.4)-1 if smooth else 2*x-1,fit[3:])
        scale=fit[1]*np.dot(w,l*(1-E(l)))
        furnace=values+(1-E(v))*scale
        grid=np.linspace(.00001,1,513)
        worst=max(abs(energy(a,grid)-E(grid)))
        assert worst<.004 and abs(scale-1)<1e-6
        print(a,mode,fit[2],diff,worst,max(abs(furnace-1)))
        results.append(dict(alpha=a,mode=mode,reduced=fit[2],v=v.tolist(),mitsuba=values,
            integral_error=diff,fit_error=worst,compensated=furnace.tolist()))
Path(f"out/{tag}_furnace.json").write_text(json.dumps(results,indent=2)+"\n")
