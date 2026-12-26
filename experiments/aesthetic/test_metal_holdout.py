import unittest

import numpy as np

from experiments.aesthetic.run_metal_holdout import roi_mask, rmse
from experiments.aesthetic.run_metal_angle_contrast import edit_scene


class MetalHoldoutTests(unittest.TestCase):
    def test_roi_mask_is_nonempty_and_matches_dimensions(self):
        mask = roi_mask(160, 100, (.39, .18, .62, .57))
        self.assertEqual(mask.shape, (100, 160))
        self.assertGreater(int(mask.sum()), 0)
        self.assertLess(int(mask.sum()), mask.size)

    def test_rmse_zero_for_identical_images_and_restricts_to_roi(self):
        a = np.arange(4 * 6 * 3, dtype=np.float64).reshape(4, 6, 3)
        self.assertEqual(rmse(a, a), 0.0)
        mask = np.zeros((4, 6), dtype=bool)
        mask[0, 0] = True
        b = a.copy()
        b[3, 5] += 10
        self.assertEqual(rmse(a, b, mask), 0.0)

    def test_light_angle_edit_preserves_emission_area_and_center_on_holdout(self):
        with open("experiments/aesthetic/scenes/metal_eval.rt", encoding="utf-8") as stream:
            scene = stream.read()
        _, base = edit_scene(scene, 160, 100, 0)
        _, angle = edit_scene(scene, 160, 100, 20)
        self.assertAlmostEqual(angle["key_area_after"], base["key_area_after"], places=10)
        np.testing.assert_allclose(angle["light_center_after"], base["light_center_after"], atol=1e-8)
        self.assertEqual(angle["key_emission_rgb"], base["key_emission_rgb"])


if __name__ == "__main__":
    unittest.main()
