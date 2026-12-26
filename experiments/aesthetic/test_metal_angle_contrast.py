import unittest

import numpy as np

from experiments.aesthetic.run_metal_angle_contrast import edit_scene, gaussian_blur, multiscale_contrast


class MetalAngleContrastTests(unittest.TestCase):
    def test_gaussian_blur_preserves_constant_image(self):
        image = np.full((20, 32), .37, dtype=np.float64)
        np.testing.assert_allclose(gaussian_blur(image, 2.0), image, atol=1e-12)

    def test_flat_color_is_unchanged_by_multiscale_contrast(self):
        image = np.full((24, 40, 3), [.2, .3, .4], dtype=np.float64)
        result, detail = multiscale_contrast(image, .25, .15)
        np.testing.assert_allclose(result, image, atol=1e-12)
        self.assertEqual(detail["preclip_out_of_range_pixel_fraction"], 0.0)

    def test_rotated_light_keeps_center_area_and_emission(self):
        with open("scenes/studio.rt", encoding="utf-8") as stream:
            source = stream.read()
        _, base = edit_scene(source, 160, 100, 0.0)
        _, tilted = edit_scene(source, 160, 100, 20.0)
        self.assertAlmostEqual(base["key_area_before"], tilted["key_area_after"], places=10)
        np.testing.assert_allclose(base["light_center_after"], tilted["light_center_after"], atol=1e-8)
        self.assertEqual(base["key_emission_rgb"], tilted["key_emission_rgb"])


if __name__ == "__main__":
    unittest.main()
