"""Numerical check of the Studio rectangle warp against independent quadrature."""
import numpy as np


def check(rect):
    x0, x1, y0, y1, z = rect
    a, b = (y / np.hypot(y, z) for y in (y0, y1))

    def primitive(x):
        t = x / np.hypot(x, z)
        return np.arcsin(b*t) - np.arcsin(a*t)

    omega = primitive(x1) - primitive(x0)
    nodes, weights = np.polynomial.legendre.leggauss(80)
    x = x0 + (x1-x0)*(nodes+1)/2
    y = y0 + (y1-y0)*(nodes+1)/2
    density = z/(x[:, None]**2 + y**2 + z*z)**1.5
    exact = (x1-x0)*(y1-y0)/4 * (weights @ density @ weights)
    np.testing.assert_allclose(omega, exact, rtol=1e-10)

    u = (np.arange(257)+.5)/257
    v = u[::-1]
    phi = primitive(x0) + omega*u
    t = np.sin(phi) / np.hypot(b-a*np.cos(phi), a*np.sin(phi))
    x = z*t / np.sqrt(1-t*t)
    k = z*z+x*x
    h0, h1 = (y / np.sqrt(k+y*y) for y in (y0, y1))
    h = h0+v*(h1-h0)
    y = h*np.sqrt(k/(1-h*h))
    assert np.all((x0 < x) & (x < x1) & (y0 < y) & (y < y1))
    np.testing.assert_allclose((primitive(x)-primitive(x0))/omega, u, atol=1e-12)
    np.testing.assert_allclose((y/np.sqrt(k+y*y)-h0)/(h1-h0), v, atol=1e-12)


if __name__ == '__main__':
    for bounds in [(-1, 1, -1, 1, 1), (-2, 1, .4, 2, .75),
                   (.7, 4, -3, -.25, .8), (-5, -2, -3, 2, 2)]:
        check(bounds)
    print('Rectangle solid angle and inverse CDF verified in FP64')
