"""Invariants of the opt-in Bedroom material and sensor model."""
import numpy as np
from bedroom_refined import floor_atlas, finish, defocus_disk, rolloff, lens_warp


def check():
    tile = np.random.default_rng(9).random((45, 72, 3), dtype=np.float32)
    expanded, _, (u, v) = floor_atlas(tile, 0, 0, 3)
    # A change of UV domain alone must leave the periodic texels intact.
    aligned = np.roll(expanded, (-round(v*180), -round(u*144)), axis=(0, 1))
    np.testing.assert_array_equal(aligned, np.tile(tile, (4, 2, 1)))
    a, mask, _ = floor_atlas(tile, 1, 1, 3)
    b, mask2, _ = floor_atlas(tile, 0, 1, 3)
    np.testing.assert_array_equal(mask, mask2)
    assert mask[16:19, 35:105].mean() > 4*mask[80:100, 35:105].mean()
    assert a.min() >= 0 and a.max() <= 1 and not np.array_equal(a, b)
    raw = np.full((120, 180, 3), .18)
    np.testing.assert_array_equal(finish(raw, dict(optics=0, sensor=0), 9), raw)
    np.testing.assert_allclose(defocus_disk(raw, 2), raw)
    impulse = np.zeros_like(raw)
    impulse[60, 90] = 1
    np.testing.assert_array_equal(defocus_disk(impulse, 0), impulse)
    disk = defocus_disk(impulse, 1)
    np.testing.assert_allclose(disk.sum(axis=(0, 1)), 1)
    assert np.count_nonzero(disk[..., 0]) == 5
    np.testing.assert_array_equal(lens_warp(impulse), impulse)
    np.testing.assert_allclose(lens_warp(raw, .002, -.01), raw)
    line = np.zeros((33, 201, 3), np.float32)
    line[:, 180] = 1
    distorted = lens_warp(line, .02)
    np.testing.assert_array_equal(distorted[16].argmax(axis=0), [182, 180, 178])
    assert lens_warp(line, 0, -.05)[16, :, 1].argmax() < 180
    ramp = np.linspace(0, 40, 401)[:, None]*np.array([1, .5, .25])
    mapped = rolloff(ramp)
    np.testing.assert_array_equal(mapped[:26], ramp[:26])
    assert (np.diff(mapped[:, 0]) > 0).all() and mapped.max() < 5.5
    np.testing.assert_allclose(mapped[:, 0], mapped[:, 2]*4)
    optics = finish(raw, dict(optics=1, sensor=0), 9)
    assert optics[0, 0, 0] < optics[60, 90, 0] <= .180001
    shot = finish(raw, dict(optics=0, sensor=1), 9)
    np.testing.assert_array_equal(shot, finish(raw, dict(optics=0, sensor=1), 9))
    correlation = np.corrcoef(shot.reshape(-1, 3).T)[0, 1]
    assert .93 < correlation < .95
    print("UV, spatial mask, optics, sensor and OFF checks passed")


if __name__ == "__main__":
    check()
