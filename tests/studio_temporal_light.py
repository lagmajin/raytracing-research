"""Independent arithmetic checks for Studio daylight feedback and queue thinning."""
from itertools import product

import numpy as np


def check():
    # Midpoints avoid endpoint ties. Test the interval mapping against the
    # explicit PMF, including a history lamp equal to the current preference.
    draw = (np.arange(65536, dtype=np.float32) + .5) / 65536
    for count, mass, adapt in product((6, 10, 31), (0., .34375, .9375), (0., .07, .25)):
        dominant = count // 2
        base = np.full(count, (1 - mass) / count)
        base[dominant] += mass
        for learned in (0, dominant, count - 1):
            mixture = (1 - adapt) * base
            mixture[learned] += adapt
            x = np.maximum(0, draw - adapt) / (1 - adapt)
            uniform = np.floor(np.maximum(0, x - mass) * count / (1 - mass))
            lamp = np.where(draw < adapt, learned, np.where(x < mass, dominant, uniform))
            observed = np.bincount(lamp.astype(int), minlength=count) / len(draw)
            np.testing.assert_allclose(observed, mixture, atol=3 / len(draw), rtol=0)
            assert np.all(mixture > 0)
            # Include a clipped lamp and a fully occluded one.
            original = np.minimum(np.arange(count) / base, 9.)
            corrected = original * base / mixture
            np.testing.assert_allclose(mixture @ corrected, base @ original)
            np.testing.assert_allclose(.5 * (2 * original), original)


if __name__ == '__main__':
    check()
