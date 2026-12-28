"""Check the spherical-cap proposal against independent hemisphere quadrature."""
import numpy as np


def unit(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


def check(z, ax, ay):
    v = np.array([np.sqrt(1-z*z), 0., z])
    a = np.array([ax, ay, 1.])
    view = unit(v*a)
    u, w = np.meshgrid((np.arange(512)+.5)/512, (np.arange(512)+.5)/512)
    phi = 2*np.pi*w

    def sphere(t):
        r = np.sqrt(1-t*t)
        return np.stack([r*np.cos(phi), r*np.sin(phi), t], axis=-1)

    h = unit((view+sphere(1-u*(1+view[2])))*a)
    reflected = 2*(h@v)[..., None]*h-v
    # Do not renormalize the PDF after discarding below-surface directions.
    hq = unit(v+sphere(u))
    d = np.sum((hq/a)**2, axis=-1)
    prob = np.mean(1/(ax*ay*d*d*(z+np.linalg.norm(v*a))))
    observed = np.mean(reflected[..., 2] > 0)
    assert abs(prob-observed) < .002, (prob, observed)
    print(z, ax, ay, prob, observed)


if __name__ == '__main__':
    check(1., .35, .35)
    check(.6, .42, .18)
    check(.15, .25, .55)
