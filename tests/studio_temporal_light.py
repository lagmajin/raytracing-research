"""Independent arithmetic checks for Studio daylight feedback and queue thinning."""
from itertools import product

import numpy as np


def check():
    # Every full tile cycles through all donors, including off-axis tiles.
    # A partial tile falls back to its own pixel outside the film.
    for width, height in [(1, 1), (13, 15), (32, 16)]:
        for x, y in product(range(0, width, 8), range(0, height, 8)):
            seen = set()
            for sample in range(64):
                slot = (sample * 37 + (x >> 3) * 13 + (y >> 3) * 7) & 63
                px, py = x + (slot & 7), y + (slot >> 3)
                if px < width and py < height:
                    seen.add(py * width + px)
            assert len(seen) == min(8, width - x) * min(8, height - y)
    # Decayed visibility estimates remain inside the unit interval.
    yes = attempts = 0.
    for visible in [1, 0, 0, 1, 1, 0] * 20:
        yes, attempts = yes * .9375 + visible, attempts * .9375 + 1
        assert 0 < (yes + 1) / (attempts + 2) < 1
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
            for prob in (.5, .25):
                np.testing.assert_allclose(prob * (original / prob), original)


if __name__ == '__main__':
    check()
