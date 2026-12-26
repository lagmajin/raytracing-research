"""Linear XYZ diagnostics. CIEDE2000 follows Sharma, Wu and Dalal (2005), kL=kC=kH=1."""
import numpy as np

from spectral_data import WHITE


def xyz_to_lab(xyz, white=WHITE):
    t = np.asarray(xyz, dtype=np.float64) / white
    delta = 6. / 29.
    f = np.where(t > delta**3, np.cbrt(t), t / (3*delta**2) + 4./29.)
    x, y, z = np.moveaxis(f, -1, 0)
    return np.stack((116*y - 16, 500*(x-y), 200*(y-z)), axis=-1)


def delta_e_00(lab1, lab2):
    l1, a1, b1 = np.moveaxis(np.asarray(lab1, dtype=np.float64), -1, 0)
    l2, a2, b2 = np.moveaxis(np.asarray(lab2, dtype=np.float64), -1, 0)

    def chroma_term(c):
        return np.sqrt(c**7 / (c**7 + 25**7))

    def polar(a, b):
        c = np.hypot(a, b)
        h = np.where(c == 0, 0., np.degrees(np.arctan2(b, a)) % 360)
        return c, h

    adjust = 1 + .5 * (1 - chroma_term(.5*(np.hypot(a1, b1)+np.hypot(a2, b2))))
    c1, h1 = polar(adjust*a1, b1)
    c2, h2 = polar(adjust*a2, b2)
    achromatic = (c1*c2 == 0)
    dh = h2-h1
    wrap = np.abs(dh) > 180
    arc = np.where(achromatic, 0., np.where(wrap, dh-360*np.sign(dh), dh))
    hsum = h1+h2
    h = np.where(achromatic, hsum,
                 .5*np.where(wrap, hsum + np.where(hsum < 360, 360, -360), hsum))
    c = .5*(c1+c2)
    l = .5*(l1+l2)

    def cos(x):
        return np.cos(np.radians(x))

    t = 1-.17*cos(h-30)+.24*cos(2*h)+.32*cos(3*h+6)-.20*cos(4*h-63)
    rot = -2*chroma_term(c)*np.sin(np.radians(60*np.exp(-((h-275)/25)**2)))
    dl = (l2-l1) / (1+.015*(l-50)**2/np.sqrt(20+(l-50)**2))
    dc = (c2-c1) / (1+.045*c)
    dH = 2*np.sqrt(c1*c2)*np.sin(np.radians(arc/2)) / (1+.015*c*t)
    return np.sqrt(np.maximum(0, dl*dl + dc*dc + dH*dH + rot*dc*dH))


def difference(a, b):
    return delta_e_00(xyz_to_lab(a), xyz_to_lab(b))


def compare(a, b, masks):
    delta = a-b
    values = {"relative_rmse": float(np.linalg.norm(delta)/np.linalg.norm(b)),
              "rmse": float(np.sqrt(np.mean(delta**2))),
              "max_abs": float(np.max(np.abs(delta)))}
    for name, mask in masks.items():
        first, second = a[mask].mean(axis=0), b[mask].mean(axis=0)
        values[name] = {"delta_e": float(difference(first, second)), "xyz": first.tolist(),
                        "relative_rmse": float(np.linalg.norm(delta[mask])/np.linalg.norm(b[mask]))}
    return values
