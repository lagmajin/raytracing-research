from pathlib import Path
import importlib.util
import tempfile
import unittest

import numpy as np

MODULE = Path(__file__).resolve().parents[1] / "tools" / "adaptive_budget_render.py"
spec = importlib.util.spec_from_file_location("adaptive_budget_render", MODULE)
adaptive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adaptive)


class AdaptiveBudgetTests(unittest.TestCase):
    def test_budget_conserves_exact_mean_and_spends_on_noisy_tiles(self):
        a = np.zeros((8, 8, 3), dtype=np.float32)
        b = a.copy()
        b[:4, :4] = 1
        budget = adaptive.make_budget(a, b, mean=8, minimum=2, maximum=14, tile=4)
        self.assertEqual(int(budget.sum()), 8 * 64)
        self.assertEqual(int(budget.min()), 2)
        self.assertEqual(int(budget.max()), 14)
        self.assertTrue(np.all(budget[:4, :4] == 14))

    def test_invalid_dimensions_and_nonfinite_pilots_fail(self):
        a = np.zeros((8, 8, 3), dtype=np.float32)
        with self.assertRaises(ValueError):
            adaptive.make_budget(a, a[:4], 8, 2, 14, 4)
        a[0, 0, 0] = np.nan
        with self.assertRaises(ValueError):
            adaptive.make_budget(a, a, 8, 2, 14, 4)


if __name__ == "__main__":
    unittest.main()
