"""Independent FP64 checks of the daylight mixture before sample clamping."""
import numpy as np


def check_window(q=.25, clipped=False, sky=.5):
    # Unit diffuse receiver at the origin, window in z=2. Estimate unit
    # radiance over the entire hemisphere, including non-window directions.
    rng = np.random.default_rng(351)
    a, b, pick = rng.random((3, 300000))
    # Aperture extends beyond the local proposal on the right.
    right = 7 if clipped else 2
    width = min(right, 2*2) + 2
    r = np.sqrt(a)
    x, y, z = r*np.cos(2*np.pi*b), r*np.sin(2*np.pi*b), np.sqrt(1-a)
    guided = pick < q
    cut = 2/width
    left = cut*(1-sky)
    norm = left+(1-cut)*sky
    pick_u = a[guided]*norm
    u = np.where(pick_u < left, pick_u/(1-sky), cut+(pick_u-left)/sky)
    x[guided] = width*u-2
    y[guided] = 2*b[guided]-1
    z[guided] = 2
    length = np.sqrt(x*x+y*y+z*z)
    cosine = z/length
    t = 2/cosine
    in_y = np.abs(2*y/z) <= 1
    inside = (2*x/z >= -2) & (2*x/z <= right) & in_y
    proposal = inside & (2*x/z <= width-2)
    pdf = (1-q)*cosine/np.pi + q*proposal*t*t/(2*width*cosine)*np.where(x<0,1-sky,sky)/norm
    weight = cosine/(np.pi*pdf)
    np.testing.assert_allclose(weight.mean(), 1, atol=.003)
    # Integrate the aperture independently in area measure.
    u, w = np.polynomial.legendre.leggauss(40)
    scale = (right+2)/2
    xx = scale*(1+u[:, None])-2
    target = scale/np.pi * (w @ (4/(4+xx**2+u**2)**2) @ w)
    np.testing.assert_allclose((inside*weight).mean(), target, atol=.003)


def check_lamps():
    for count in (6, 10, 255):
        u = (np.arange(count*3200)+.5)/(count*3200)
        for dominant in (0, count-1):
            for mass in (0, .09375, .125, .25, .34375, .375, .0625 if count >= 7 else 0):
                k = np.where(u < mass, dominant, np.floor((u-mass)*count/(1-mass))).astype(int)
                prob = (1-mass)/count + mass*(k == dominant)
                np.testing.assert_allclose(np.bincount(k, weights=1/prob)/len(u), np.ones(count))


def check_strips():
    # Four unequal projected masses on equal-width strips, including a
    # nearly clipped child. Verify the actual clamped PDF, not the target.
    rng = np.random.default_rng(40)
    for along_u in (False, True):
        uv = rng.random((2, 300000))
        draw = uv[int(not along_u)]
        density = np.ones_like(draw)
        index = np.zeros_like(draw, dtype=int)
        for probs in ([.27], [.01, .64]):
            q = np.clip(np.asarray(probs)[index], .025, .975)
            high = draw >= q
            prob = np.where(high, 1-q, q)
            draw = (draw-high*q)/prob
            index = 2*index + high
            density *= 2*prob
        uv[int(not along_u)] = (index+draw)/4
        np.testing.assert_allclose(np.mean(1/density), 1, atol=.01)
        np.testing.assert_allclose(np.mean(uv/density, axis=1), .5, atol=.01)


if __name__ == '__main__':
    check_window()
    check_window(.375, True)
    for sky in (.125, .52, .875):
        check_window(.375, True, sky)
    check_lamps()
    check_strips()
    print('Window and discrete lamp mixtures verified before clamping')
