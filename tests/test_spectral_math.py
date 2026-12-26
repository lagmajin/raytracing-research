"""Offline invariants for spectral tables, color differences and sample allocation."""
import itertools
import json
from pathlib import Path
import sys
import tempfile
import unittest

try:
    import numpy as np
except ImportError:
    if __name__ == "__main__":
        print("NumPy unavailable, skipping spectral math")
        sys.exit(77)
    raise unittest.SkipTest("requires NumPy")

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from spectral_bands import partition, relative_variance
from spectral_data import WHITE
from spectral_metrics import delta_e_00, xyz_to_lab
from spectral_reduction import allocation, first_fit, products, reuse_bounds
from spectral_reuse import local_bounds, worst_case
from spectral_scene import generate, moment_matrix, positive_rule


class SpectralMath(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(117)
        self.weights = rng.random((61, 3))
        self.weights /= self.weights.sum(axis=0)
        self.rho = rng.random((61, 3))
        self.random = rng

    def test_color(self):
        np.testing.assert_allclose(xyz_to_lab(WHITE), [100, 0, 0], atol=1.e-11)
        np.testing.assert_allclose(xyz_to_lab(np.zeros(3)), 0., atol=1.e-11)
        # Sharma, Wu & Dalal, CIEDE2000 supplementary test data, pairs 1, 7, 9 and 11.
        a = np.array([[50, 2.6772, -79.7751], [50, 0, 0],
                      [50, 2.49, -.001], [50, 2.49, -.001]])
        b = np.array([[50, 0, -82.7485], [50, -1, 2], [50, -2.49, .0009], [50, -2.49, .0011]])
        ref = [2.0425, 2.3669, 7.1792, 7.2195]
        np.testing.assert_allclose(delta_e_00(a, b), ref, rtol=0, atol=5.1e-5)
        np.testing.assert_allclose(delta_e_00(b, a), ref, rtol=0, atol=5.1e-5)
        np.testing.assert_allclose(delta_e_00(a, a), 0.)

    def test_positive_moments(self):
        for method, order, duplicate in itertools.product(("qr", "svd"), [1, 2], [False, True]):
            rho = self.rho.copy()
            if duplicate:
                rho[:, 0] = rho[:, 1]
            ids, w, e = positive_rule(self.weights, rho, order, method=method)
            truth = moment_matrix(self.weights, rho, order)
            self.assertLessEqual(len(ids), truth.shape[1])
            self.assertTrue(np.all(w >= 0))
            self.assertLess(e, 1.e-11)
            np.testing.assert_allclose(moment_matrix(w, rho[ids], order).sum(0),
                                       truth.sum(0), rtol=0, atol=1.e-11)

    def test_unknown_and_interval_enclosures(self):
        ids, w, _ = positive_rule(self.weights, self.rho, 1)
        d = self.weights.copy()
        d[ids] -= w
        # Per-channel extremizers choose the positive or negative part of the signed weights.
        extremizers = np.vstack([d.T > 0, d.T < 0])
        np.testing.assert_allclose(worst_case(d), abs(extremizers @ d).max(0))
        spectra = self.random.random((15, len(d)))
        approx = np.tile(self.rho[:, 1], (len(spectra), 1))
        actual = np.abs(spectra @ d)
        self.assertTrue(np.all(actual <= reuse_bounds(self.weights, self.rho, ids, w, 1, spectra)+1.e-13))
        previous = np.inf
        for block in (64, 32, 16, 8, 4, 2, 1):
            bound = local_bounds(d, approx, spectra-approx, block)
            self.assertTrue(np.all(bound <= previous+1.e-13))
            self.assertTrue(np.all(actual <= bound+1.e-13))
            previous = bound
        np.testing.assert_allclose(bound, actual, atol=1.e-13)

    def test_omission(self):
        top = self.rho.max(axis=1)
        for n in range(1, 6):
            mask, bound = first_fit(self.weights, top**n, .03)
            actual = products(self.rho, n)[:, mask] @ self.weights[mask]
            self.assertTrue(mask.any() and not mask.all())
            self.assertTrue(np.all(actual <= bound+1.e-13) and np.all(bound <= .03))

    def test_split_atoms(self):
        p = np.array([0., .005, .005, 0., .495, .495])
        counts = [1, 3]
        pieces = partition(p, counts)
        self.assertTrue(np.all(pieces[:, 4] > 0))
        np.testing.assert_allclose(pieces.sum(0), p, atol=1.e-14)
        np.testing.assert_allclose(pieces.sum(1), [.25, .75])
        f = np.array([0., 0., 2., 0., 0., 2.])[None, :, None]
        fixed = [np.r_[p[:3], 0., 0., 0.], np.r_[0., 0., 0., p[3:]]]
        iid = relative_variance([p], [4], f)
        np.testing.assert_allclose(iid, .25)
        np.testing.assert_allclose(relative_variance(fixed, counts, f), .3268)
        self.assertTrue(np.all(relative_variance(pieces, counts, f) <= iid))
        with self.assertRaises(ValueError):
            partition(p, [4, 0])
        with self.assertRaises(ValueError):
            partition([1.1, -.1], [1, 1])

    def test_allocation(self):
        v = np.array([[3., .1, 1.], [0., 2., 10.], [0., 0., 0.]])
        actual = allocation(v, 13)
        candidates = np.array([p for p in itertools.product(range(1, 12), repeat=3) if sum(p) == 13])
        expected = (v[:, None, :]/candidates).sum(2).min(1)
        np.testing.assert_allclose((v/actual).sum(1), expected)
        with self.assertRaises(ValueError):
            allocation(v, 2)

    def test_mismatched_cached_inputs(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"inputs.json").write_text(json.dumps({"size": 96, "family": "brendel"}))
            for size, family, objects in [(64, "brendel", False), (96, "gaussian", False),
                                          (96, "brendel", True)]:
                with self.assertRaisesRegex(ValueError, "separate output"):
                    generate(d, size, family=family, objects=objects)


if __name__ == "__main__":
    unittest.main()
