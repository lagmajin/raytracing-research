"""Independent FP64 checks of the daylight mixture before sample clamping."""
import numpy as np


def check_window():
    # Unit diffuse receiver at the origin, window in z=2. Estimate unit
    # radiance over the entire hemisphere, including non-window directions.
    rng = np.random.default_rng(351)
    a, b, pick = rng.random((3, 300000))
    q = .25
    r = np.sqrt(a)
    x, y, z = r*np.cos(2*np.pi*b), r*np.sin(2*np.pi*b), np.sqrt(1-a)
    guided = pick < q
    x[guided] = 4*a[guided]-2
    y[guided] = 2*b[guided]-1
    z[guided] = 2
    length = np.sqrt(x*x+y*y+z*z)
    cosine = z/length
    t = 2/cosine
    inside = (np.abs(2*x/z) <= 2) & (np.abs(2*y/z) <= 1)
    pdf = (1-q)*cosine/np.pi + q*inside*t*t/(8*cosine)
    weight = cosine/(np.pi*pdf)
    np.testing.assert_allclose(weight.mean(), 1, atol=.003)
    # Integrate the aperture independently in area measure.
    u, w = np.polynomial.legendre.leggauss(40)
    target = 2/np.pi * (w @ (4/(4+4*u[:, None]**2+u**2)**2) @ w)
    np.testing.assert_allclose((inside*weight).mean(), target, atol=.003)


def check_lamps():
    for count in (6, 10, 255):
        u = (np.arange(count*1600)+.5)/(count*1600)
        for dominant in (0, count-1):
            for mass in (0, .125, .25, .375, .0625 if count >= 7 else 0, .09375 if count >= 7 else 0):
                k = np.where(u < mass, dominant, np.floor((u-mass)*count/(1-mass))).astype(int)
                prob = (1-mass)/count + mass*(k == dominant)
                np.testing.assert_allclose(np.bincount(k, weights=1/prob)/len(u), np.ones(count))


if __name__ == '__main__':
    check_window()
    check_lamps()
    print('Window and discrete lamp mixtures verified before clamping')
