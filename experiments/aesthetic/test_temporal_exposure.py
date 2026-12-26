import unittest

import numpy as np

from experiments.aesthetic.run_temporal_exposure import smooth_sequence, target_ev


class TemporalExposureTests(unittest.TestCase):
    def test_uniform_four_x_light_step_changes_target_by_minus_two_stops(self):
        source = np.full((8, 8, 3), 0.25, dtype=np.float64)
        self.assertAlmostEqual(target_ev(source * 4.0) - target_ev(source), -2.0, places=10)

    def test_cut_reset_jumps_to_target_and_no_reset_keeps_lag(self):
        targets = [2.0] * 5 + [0.0] * 5 + [3.0] * 5
        reset = smooth_sequence(targets, {10}, .35, .25, True)
        no_reset = smooth_sequence(targets, {10}, .35, .25, False)
        self.assertEqual(reset[10], targets[10])
        self.assertNotEqual(no_reset[10], targets[10])
        self.assertAlmostEqual(reset[5], 1.75)

    def test_fixed_step_limit_holds_during_smoothing(self):
        values = smooth_sequence([1.0] + [-1.0] * 8, set(), .35, .25, False)
        self.assertTrue(all(abs(b - a) <= .25 + 1e-12 for a, b in zip(values, values[1:])))


if __name__ == "__main__":
    unittest.main()
