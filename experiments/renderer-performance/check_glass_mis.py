"""Independent scalar checks for the Studio rough-glass MIS directional measures."""
import math
import numpy as np


def check():
    rng = np.random.default_rng(30)
    for radius in (.01, .5, 3.0):
        for distance in (.25, 2., 20.):
            # Projected-solid-angle sampling of the receiver-facing disk.
            u = rng.random(4096)
            r2 = radius**2
            d2 = distance**2
            cs = np.sqrt(1 - u*r2/(d2+r2))
            z = distance*cs
            t = d2/z
            scale = 1/(math.pi*r2)
            inv_pdf = t/(distance*(d2+r2)*scale)
            assert np.all(z*z*(d2+r2) >= d2*d2)
            np.testing.assert_allclose(inv_pdf*cs, math.pi*r2/(d2+r2))
            np.testing.assert_allclose(t*cs, distance)
            # Integral of 1 over the subtended cap (midpoint quadrature).
            s = (np.arange(32768)+.5)/32768
            omega = np.mean(math.pi*r2/(d2+r2)/np.sqrt(1-s*r2/(d2+r2)))
            exact = 2*math.pi*(1-distance/math.sqrt(d2+r2))
            np.testing.assert_allclose(omega, exact, rtol=1e-7)
            # For uniform area on the same disk, dOmega=cos/t^2 dA.
            t2 = d2 + u*r2
            z = d2/np.sqrt(t2)
            dist = d2/z
            inv_area_direction_pdf = math.pi*r2*distance/dist**3
            np.testing.assert_allclose(inv_area_direction_pdf,
                                       math.pi*r2*np.sqrt(d2/t2)/t2)
            assert np.all(z*z*(d2+r2) >= d2*d2)

    # A skew quad checks the inverse hit without assuming orthogonal axes.
    du, dv = np.array([2., .7, .1]), np.array([.3, -1., .4])
    center = np.array([.3, -.6, 4.])
    area = np.cross(du, dv)
    for a, b in rng.uniform(-1, 1, (1024, 2)):
        delta = center+a*du+b*dv
        wi = delta/np.linalg.norm(delta)
        projected = -area@wi
        assert projected > 0
        t = -(area@center)/projected
        q = np.cross(center, wi)
        inside = max(abs(q@du), abs(q@dv)) <= .5*projected
        assert inside == (max(abs(a), abs(b)) <= .5)
        np.testing.assert_allclose(t, np.linalg.norm(delta))

    for lamps in (1, 17, 64):
        for eta in (1/1.45, 1.45):
            ci = rng.uniform(.01, 1., 4096)
            ct = np.sqrt(np.maximum(0., 1-eta**2*(1-ci**2)))
            # Refraction half-vector length from Snell's law.
            incoming = np.stack([np.sqrt(1-ci**2), ci], axis=1)
            valid = ct > 0
            outgoing = np.stack([-eta*incoming[:, 0], -ct], axis=1)
            h = eta*incoming[valid]+outgoing[valid]
            norm2 = np.sum(h*h, axis=1)
            np.testing.assert_allclose(norm2, (eta*ci[valid]-ct[valid])**2)
            p_b = ci[valid]*ct[valid]/norm2
            p_l = rng.uniform(.001, 100., len(p_b))
            ratio = lamps*p_b/p_l
            np.testing.assert_allclose(4/(4+ratio)+p_b/(p_b+4*p_l/lamps), 1.)


if __name__ == '__main__':
    check()
    print('glass MIS measures passed')
