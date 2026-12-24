import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from bench_ray_cone_path import equal_quality
from validate_ray_cone_quality import validate


class EqualQualityTests(unittest.TestCase):
    def rows(self):
        return [dict(mode=m, spp=n, seed=s, mse_cross=e + s * .01,
                     gpu_ms=n * (1 if m == "fixed" else 2), resident_wall_ms=n * 3)
                for m in ("fixed", "cone") for n in (16, 64) for s in range(4)
                for e in [1 / n if m == "fixed" else 2 / n]]

    def test_paired_selection(self):
        result = equal_quality(self.rows(), targets=(16, 64))
        self.assertEqual(result["16"]["bootstrap_supported_fastest_cone_spp"], "64")
        self.assertIsNone(result["64"]["nominal_fastest_cone_spp"])
        self.assertAlmostEqual(result["16"]["candidates"]["16"]["mse_delta"], 1 / 16)

    def test_missing_or_duplicate_pairs_rejected(self):
        rows = self.rows()
        for bad in ([], rows[:-1], rows + rows[:1]):
            with self.assertRaises(ValueError):
                equal_quality(bad)

    def test_holdout_rejects_seed_overlap(self):
        selection = dict(reference_seed=900001, results=[dict(rows=self.rows())])
        with self.assertRaises(ValueError):
            validate(selection, selection)
        holdout = dict(reference_seed=900003, results=[dict(rows=[dict(r, seed=r["seed"]+10)
                                                                  for r in self.rows()])])
        with self.assertRaises(ValueError):
            validate(selection, holdout)


if __name__ == "__main__":
    unittest.main()
