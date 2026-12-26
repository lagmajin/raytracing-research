import unittest

import numpy as np

from experiments.aesthetic.oklab_grading import (
    color_protection_masks,
    linear_srgb_to_oklab,
    oklab_to_linear_srgb,
    rotate_eligible_hues,
)


class OKLabGradingTests(unittest.TestCase):
    def test_linear_srgb_oklab_round_trip(self):
        rng = np.random.default_rng(43)
        rgb = rng.uniform(0.0, 1.0, size=(32, 24, 3))
        restored = oklab_to_linear_srgb(linear_srgb_to_oklab(rgb))
        self.assertLess(float(np.max(np.abs(restored - rgb))), 3e-6)

    def test_neutral_and_selected_warm_colors_are_protected(self):
        rgb = np.array([[[.4, .4, .4], [.8, .25, .05], [.05, .25, .8]]], dtype=np.float64)
        lab = linear_srgb_to_oklab(rgb)
        neutral, warm, _, _ = color_protection_masks(lab)
        eligible = ~(neutral | warm)
        changed = rotate_eligible_hues(lab, 180, 1.0, eligible)
        np.testing.assert_allclose(changed[neutral | warm], lab[neutral | warm], atol=1e-12)
        self.assertGreater(float(np.linalg.norm(changed[0, 2, 1:] - lab[0, 2, 1:])), .05)

    def test_hue_rotation_preserves_chroma_when_scale_is_one(self):
        rgb = np.array([[[.08, .24, .65]]], dtype=np.float64)
        lab = linear_srgb_to_oklab(rgb)
        eligible = np.ones((1, 1), dtype=bool)
        changed = rotate_eligible_hues(lab, 37, 1.0, eligible)
        chroma_before = np.linalg.norm(lab[..., 1:])
        chroma_after = np.linalg.norm(changed[..., 1:])
        self.assertAlmostEqual(float(chroma_before), float(chroma_after), places=12)


if __name__ == "__main__":
    unittest.main()
