"""Unit smoke test for EXR channel packing; fake encoder if Mitsuba is unavailable."""
import importlib
import json
from pathlib import Path
import sys
import tempfile
import types

import numpy as np


class FakeBitmap:
    captured = None

    class PixelFormat:
        MultiChannel = object()

    class FileFormat:
        OpenEXR = object()

    def __init__(self, image, pixel_format, channel_names):
        assert pixel_format is self.PixelFormat.MultiChannel
        self.image = np.asarray(image).copy()
        self.names = list(channel_names)
        FakeBitmap.captured = (self.image, self.names)

    def write(self, path, file_format):
        assert file_format is self.FileFormat.OpenEXR
        Path(path).write_bytes(b"fake EXR payload")


fake_mi = types.SimpleNamespace(Bitmap=FakeBitmap, set_variant=lambda _name: None)
sys.modules["mitsuba"] = fake_mi
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
export_exr = importlib.import_module("export_exr")


def write_pfm(path, image):
    image = np.asarray(image, dtype="<f4")
    h, w, c = image.shape
    assert c == 3
    path.write_bytes(f"PF\n{w} {h}\n-1.0\n".encode("ascii") + np.flipud(image).tobytes())


def main():
    with tempfile.TemporaryDirectory(prefix="export-render-exr-") as temp:
        root = Path(temp)
        h, w = 2, 3
        beauty = np.arange(h * w * 3, dtype=np.float32).reshape(h, w, 3) / 11
        beauty_path = root / "beauty.pfm"
        write_pfm(beauty_path, beauty)
        prefix = root / "aov"
        file_map = {}
        expected = {}
        for key, suffix, scale in (("depth", ".depth.pfm", 0.1),
                                   ("position", ".position.pfm", 0.2),
                                   ("normal", ".normal.pfm", 0.3),
                                   ("geometric_normal", ".geometric_normal.pfm", 0.4),
                                   ("albedo", ".albedo.pfm", 0.5),
                                   ("uv", ".uv.pfm", 0.6)):
            image = np.full((h, w, 3), scale, dtype=np.float32)
            write_pfm(Path(str(prefix) + suffix), image)
            file_map[key] = "<prefix>" + suffix
            expected[key] = image
        primitive = np.array([0, 1, 2, 1, 0xffffffff, 0], dtype="<u4")
        material = np.array([1, 0, 1, 1, 0xffffffff, 0], dtype="<u4")
        for key, suffix, ids in (("primitive_id", ".primitive.u32le", primitive),
                                 ("material_id", ".material.u32le", material)):
            Path(str(prefix) + suffix).write_bytes(ids.tobytes())
            file_map[key] = "<prefix>" + suffix
        metadata = {"width": w, "height": h, "files": file_map,
                    "id_format": export_exr.ID_FORMAT, "miss_id": 0xffffffff,
                    "primitive_count": 3, "material_count": 2, "materials": ["a", "b"]}
        Path(str(prefix) + ".json").write_text(json.dumps(metadata), encoding="utf-8")

        output = root / "combined.exr"
        export_exr.export(beauty_path, output, prefix)
        image, names = FakeBitmap.captured
        assert image.shape == (h, w, 22), image.shape
        assert names[:3] == ["R", "G", "B"]
        assert "primitive_id.hi16" in names and "material_id.lo16" in names
        for key, data in expected.items():
            if key == "depth":
                indices = [names.index("depth")]
                np.testing.assert_array_equal(image[..., indices[0]:indices[0] + 1], data[..., :1])
            elif key == "uv":
                np.testing.assert_array_equal(image[..., names.index("uv.U"):names.index("uv.U") + 2], data[..., :2])
            else:
                channel = names.index(f"{key}." + ("R" if key == "albedo" else "X"))
                np.testing.assert_array_equal(image[..., channel:channel + 3], data)
        for key, ids in (("primitive_id", primitive), ("material_id", material)):
            hi = image[..., names.index(key + ".hi16")].astype(np.uint32)
            lo = image[..., names.index(key + ".lo16")].astype(np.uint32)
            np.testing.assert_array_equal((hi << np.uint32(16)) | lo, ids.reshape(h, w))
        high, low = export_exr.encode_u32_halves(np.array([0xFEDCBA98], dtype=np.uint32))
        assert (int(high[0]) << 16) | int(low[0]) == 0xFEDCBA98

        assert output.read_bytes() == b"fake EXR payload"

        # Denoise guides are a distinct two-file contract from rt_aov's AOV sets.
        guide_prefix = root / "denoise"
        guide_albedo = np.full((h, w, 3), 0.25, dtype=np.float32)
        guide_normal = np.zeros((h, w, 3), dtype=np.float32)
        guide_normal[..., 2] = 1.0
        write_pfm(Path(str(guide_prefix) + ".albedo.pfm"), guide_albedo)
        write_pfm(Path(str(guide_prefix) + ".normal.pfm"), guide_normal)
        guide_output = root / "guides.exr"
        export_exr.export(beauty_path, guide_output, denoise_prefix=guide_prefix)
        guide_image, guide_names = FakeBitmap.captured
        assert guide_image.shape == (h, w, 9)
        assert guide_names == ["R", "G", "B", "albedo.R", "albedo.G", "albedo.B",
                               "normal.X", "normal.Y", "normal.Z"]
        np.testing.assert_array_equal(guide_image[..., 3:6], guide_albedo)
        np.testing.assert_array_equal(guide_image[..., 6:9], guide_normal)
        assert guide_output.read_bytes() == b"fake EXR payload"
        try:
            export_exr.export(beauty_path, root / "missing-guide.exr", denoise_prefix=root / "missing")
        except ValueError as exc:
            assert "requires both" in str(exc)
        else:
            raise AssertionError("incomplete denoise guide pair was accepted")
        try:
            export_exr.export(beauty_path, root / "bad-guide.exr", prefix,
                              denoise_prefix=guide_prefix)
        except ValueError as exc:
            assert "cannot be combined" in str(exc)
        else:
            raise AssertionError("rt_aov and denoise guide prefixes were combined")
        nonfinite_prefix = root / "nonfinite"
        write_pfm(Path(str(nonfinite_prefix) + ".albedo.pfm"),
                  np.full((h, w, 3), np.nan, dtype=np.float32))
        write_pfm(Path(str(nonfinite_prefix) + ".normal.pfm"), guide_normal)
        try:
            export_exr.export(beauty_path, root / "nonfinite.exr", denoise_prefix=nonfinite_prefix)
        except ValueError as exc:
            assert "non-finite" in str(exc)
        else:
            raise AssertionError("non-finite denoise guide was accepted")
        try:
            export_exr.export(beauty_path, output, prefix)
        except ValueError as exc:
            assert "refusing to overwrite" in str(exc)
        else:
            raise AssertionError("existing EXR was overwritten")

        bad = root / "bad"
        bad_meta = dict(metadata)
        bad_meta["files"] = {"primitive_id": "wrong-primitive.u32le", "material_id": "wrong-material.u32le"}
        Path(str(bad) + ".json").write_text(json.dumps(bad_meta), encoding="utf-8")
        try:
            export_exr.export(beauty_path, root / "bad.exr", bad)
        except ValueError as exc:
            assert "unexpected filename" in str(exc)
        else:
            raise AssertionError("invalid ID filename was accepted")

        for field in ("primitive_count", "material_count"):
            incomplete = dict(metadata)
            del incomplete[field]
            if field == "material_count":
                del incomplete["materials"]
            incomplete_prefix = root / ("missing-" + field)
            incomplete["files"] = {key: file_map[key] for key in ("primitive_id", "material_id")}
            for suffix in (".primitive.u32le", ".material.u32le"):
                Path(str(incomplete_prefix) + suffix).write_bytes(Path(str(prefix) + suffix).read_bytes())
            Path(str(incomplete_prefix) + ".json").write_text(json.dumps(incomplete), encoding="utf-8")
            try:
                export_exr.export(beauty_path, root / ("missing-" + field + ".exr"), incomplete_prefix)
            except ValueError as exc:
                assert field in str(exc), (field, str(exc))
            else:
                raise AssertionError(f"ID metadata without {field} was accepted")
    print("export_exr ID CLI passed: PFM channels, exact uint32 split channels, metadata validation, overwrite protection")


if __name__ == "__main__":
    main()
