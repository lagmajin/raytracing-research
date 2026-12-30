"""Smoke and rejection tests using the installed MaterialX libraries."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import MaterialX as mx
from openpbr_scene import convert


class TestImport(unittest.TestCase):
    def lower(self, metal, rough, weight, extra=False):
        doc = mx.createDocument()
        node = doc.addNode("open_pbr_surface", "surface", "surfaceshader")
        node.setInputValue("base_metalness", float(metal))
        node.setInputValue("specular_roughness", float(rough))
        node.setInputValue("specular_weight", float(weight))
        if extra:
            node.setInputValue("coat_weight", 0.3)
        doc.addMaterialNode("sample", node)
        with TemporaryDirectory() as folder:
            src, scene, out = [Path(folder)/f for f in ("in.mtlx", "a.rt", "b.rt")]
            mx.writeToXmlFile(doc, str(src))
            scene.write_text("material sample diffuse 1 1 1\n")
            convert(src, scene, out)
            return out.read_text().split()

    def test_supported(self):
        self.assertEqual(self.lower(0, .5, 0)[2], "diffuse")
        result = self.lower(1, .5, 1)
        self.assertEqual(result[2], "openpbr_metal")
        self.assertEqual(float(result[-1]), .25)

    def test_unsupported(self):
        for params in [(1, .1, 1), (.5, .5, 1), (1, .5, 1, True)]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.lower(*params)


if __name__ == "__main__":
    unittest.main()
