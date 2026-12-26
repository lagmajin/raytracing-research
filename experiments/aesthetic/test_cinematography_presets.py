import json
import unittest
from pathlib import Path

from experiments.aesthetic.run_cinematography_presets import apply_settings


ROOT = Path(__file__).resolve().parents[2]


class CinematographyPresetTests(unittest.TestCase):
    def load(self, name):
        return json.loads((ROOT / "experiments" / "aesthetic" / "presets" / f"{name}.json").read_text(encoding="utf-8"))

    def test_presets_round_trip_as_independent_json_components(self):
        for name in ("high_key", "low_key", "backlight"):
            config = self.load(name)
            encoded = json.dumps(config, sort_keys=True)
            self.assertEqual(json.loads(encoded), config)
            self.assertIn("exposure_ev", config)
            self.assertEqual(set(config["lighting"]), {"key_scale", "fill_scale", "key_tilt_deg"})

    def test_exposure_reset_leaves_lighting_and_camera(self):
        source = (ROOT / "scenes" / "studio.rt").read_text(encoding="utf-8")
        config = self.load("backlight")
        text, ev, applied = apply_settings(source, config, 160, 100, ("exposure",))
        self.assertEqual(ev, 0.0)
        self.assertEqual(applied["key_scale"], config["lighting"]["key_scale"])
        self.assertEqual(applied["key_tilt_deg"], config["lighting"]["key_tilt_deg"])
        self.assertIn("size 160 100", text)

    def test_lighting_reset_leaves_exposure(self):
        source = (ROOT / "experiments" / "aesthetic" / "scenes" / "metal_eval.rt").read_text(encoding="utf-8")
        config = self.load("low_key")
        _, ev, applied = apply_settings(source, config, 160, 100, ("lighting",))
        self.assertEqual(ev, config["exposure_ev"])
        self.assertEqual(applied["key_scale"], 1.0)
        self.assertEqual(applied["fill_scale"], 1.0)
        self.assertEqual(applied["key_tilt_deg"], 0.0)


if __name__ == "__main__":
    unittest.main()
