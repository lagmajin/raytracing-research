"""Run from repository root with Python. No GPU needed."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import auto_lod as lod


class AutoLodTests(unittest.TestCase):
    def test_selector(self):
        def choose(times, mse=1, mae8=0, p99=0):
            return lod.select({
                "default": dict(ms=[100,100], mse=1, mae8=0, p99=0),
                "texture": dict(ms=times, mse=mse, mae8=mae8, p99=p99),
            })
        self.assertEqual(choose([90,91]), "texture")
        for ms in ([97,99],[65,101],[0,0],[80],[float("nan"),80]):
            self.assertEqual(choose(ms), "default")
        for limit in (dict(mse=1.02),dict(mae8=1.1),dict(p99=9)):
            self.assertEqual(choose([70,70], **limit), "default")

    def test_resident_readbacks(self):
        with unittest.mock.patch.object(lod,"evaluate",return_value={"winner":"shader"}):
            session = unittest.mock.Mock()
            session.measure.side_effect = lambda m,copy=False: 90 if m=="shader" else 100
            result = lod.tune(session)
            self.assertEqual(result["winner"],"shader")
            calls = [(call.args+(False,))[:2] for call in session.measure.call_args_list]
            self.assertEqual([m for m,copy in calls if copy],["ref",*lod.MODES])
            self.assertEqual(len(calls),17)
            self.assertEqual([m for m,_ in calls[-4:]],["default","shader","shader","default"])

    def test_confirmation(self):
        for audit,expected in (([90,91],"shader"),([90,105],"default"),([98,99],"default")):
            data = {"winner":"shader"}
            lod.confirm(data,[100,100],audit)
            self.assertEqual(data["pilot"],"shader")
            self.assertEqual(data["winner"],expected)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root/"entry.json"
            with patch.object(lod,"CACHE",root):
                lod.save(path,dict(winner="texture"))
                self.assertEqual(lod.cached(path),"texture")
                path.write_text(json.dumps(dict(when=0,winner="shader")))
                self.assertIsNone(lod.cached(path))
                path.write_text("{")
                self.assertIsNone(lod.cached(path))

    def test_identity(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                lod.subprocess,"check_output",return_value="adapter1") as device:
            scene = Path(directory)/"scene.rt"
            asset = Path(directory)/"model.obj"
            asset.write_text("v 1 2 3")
            scene.write_text("obj wood model.obj")
            with patch.object(Path,"read_bytes",return_value=b"fixture"):
                key = lod.identity("dxr",scene)
                self.assertNotEqual(key,lod.identity("vulkan",scene))
                asset.write_text("v 1 2 333")
                self.assertNotEqual(key,lod.identity("dxr",scene))
                key = lod.identity("dxr",scene)
                device.return_value = "adapter2"
                self.assertNotEqual(key,lod.identity("dxr",scene))
                device.return_value = "adapter1\nadapter2"
                self.assertIsNone(lod.identity("dxr",scene))


if __name__ == "__main__":
    unittest.main()
