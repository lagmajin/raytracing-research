"""Calibrate three broad wood bands and a reciprocal separable paint lobe.
Run with uv run --python 3.12 --with numpy --with mitsuba==3.10.0 python
experiments/aesthetic/fit_room.py out/lumber.tgz out/paint.bsdf
"""
import hashlib
from pathlib import Path
import sys
import tarfile

import mitsuba as mi
import numpy as np

wood, paint = map(Path, sys.argv[1:])
if hashlib.sha256(wood.read_bytes()).hexdigest() != "4368b1b5b956124bd3eb7160183d7e9246afe48b3c01cabd2610c6dca97b9c65":
    raise ValueError("expected UEF lumber380_2700_1.tar.gz")
if hashlib.sha256(paint.read_bytes()).hexdigest() != "1a0b06c7ef0eaadab84d1985210677e9450b9122e2b40d761b273eee63ae944d":
    raise ValueError("expected RGL laika_ceiling_paint_18_gray_rgb.bsdf")
with tarfile.open(wood) as archive:
    spectra = np.loadtxt(archive.extractfile("pineWp.asc")).reshape(44, 2321)
bands = np.array([spectra[:, c-380-20:c-380+21].mean() for c in (610, 550, 460)])
print("pine relative tint", bands/bands.mean())

mi.set_variant("scalar_rgb")
mat = mi.load_dict(dict(type="measured", filename=str(paint.resolve())))
si = mi.SurfaceInteraction3f()
ctx = mi.BSDFContext()
mus = np.linspace(.05, 1., 20)
rho = []
for a in mus:
    si.wi = mi.Vector3f(np.sqrt(1-a*a), 0, a)
    values = []
    for b in np.sqrt((np.arange(64)+.5)/64):
        for phi in np.pi*(np.arange(64)+.5)/64:
            r = np.sqrt(1-b*b)
            wo = mi.Vector3f(r*np.cos(phi), r*np.sin(phi), b)
            values.append(np.array(mat.eval(ctx, si, wo))*np.pi/b)
    rho.append(np.mean(values, axis=0))
# Plateau at grazing. Normalize to a white paint with the scene's mean reflectance.
x = np.maximum(.2, mus)
slope, intercept = np.polyfit(x, rho, 1)
mean = intercept+slope*(2+.2**3)/3
print("paint mean", mean, "normalized slope", slope/mean)
print("DHR MAE", np.abs(rho-(intercept+x[:, None]*slope)).mean(0))
