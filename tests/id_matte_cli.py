"""Checks for id_matte; pass the built rt_aov executable as argv[1]."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise SystemExit(77)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from preview_aov import _read_ids


def run(prefix, *args):
    return subprocess.run([sys.executable, str(ROOT / "tools" / "id_matte.py"), str(prefix),
                           *map(str, args)], capture_output=True, text=True)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: id_matte_cli.py path/to/rt_aov")
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="id-matte-") as temp:
        root = Path(temp)
        opacity = root / "opacity.pfm"
        scene = root / "scene.rt"
        prefix = root / "aov" / "shot"
        opacity.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0, 0, 0))
        scene.write_text("\n".join((
            "size 12 8",
            "camera 0 0 3  0 0 0  0 1 0  45",
            "material base diffuse 0.7 0.7 0.7",
            "material other diffuse 0.4 0.4 0.4",
            f"opacity-map {opacity.name}",
            "object left",
            "sphere base -0.45 0.1 0 0.55",
            "object right",
            "sphere other 0.55 0.1 0 0.55",
            "object left",
            "quad other -1.1 0 1  1.0 0 0  0 1.1 0",
            "")), encoding="utf-8")
        subprocess.run([str(exe), str(scene), str(prefix), "--object-coverage-grid", "4"],
                       check=True, capture_output=True, text=True)
        metadata_path = Path(str(prefix) + ".json")
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        assert metadata["primitive_count"] == 3
        assert metadata["primitive_objects"] == ["left", "right", "left"]
        assert metadata["primitive_materials"] == [0, 1, 1]
        assert metadata["object_coverage"]["samples_per_pixel"] == 16
        material_ids = _read_ids(Path(str(prefix) + ".material.u32le"), metadata["width"], metadata["height"])
        primitive_ids = _read_ids(Path(str(prefix) + ".primitive.u32le"), metadata["width"], metadata["height"])
        miss = metadata["miss_id"]
        hit = material_ids != miss
        assert set(np.unique(material_ids)) == {0, 1, miss}, "scene must show material zero, material one, and misses"
        assert set(np.unique(primitive_ids)) == {0, 1, miss}

        by_name = root / "by-name.png"
        result = run(prefix, "--material-name", "base", "--output", by_name)
        assert result.returncode == 0, result.stderr
        assert "matched_pixels=" in result.stdout and "white_pixels=" in result.stdout
        name_pixels = np.array(Image.open(by_name).convert("L"))
        np.testing.assert_array_equal(name_pixels == 255, material_ids == 0)

        object_matte = root / "object-left.png"
        by_object = run(prefix, "--object-name", "left", "--output", object_matte)
        assert by_object.returncode == 0, by_object.stderr
        object_pixels = np.array(Image.open(object_matte).convert("L")) == 255
        np.testing.assert_array_equal(object_pixels, np.isin(primitive_ids, [0, 2]))

        packed_path = root / "packed-left.png"
        encoded = dict(metadata)
        encoded.pop("primitive_objects")
        encoded["primitive_object_runs"] = [[2, "left"]]
        metadata_path.write_text(json.dumps(encoded))
        bad = run(prefix, "--object-name", "left", "--output", packed_path)
        assert bad.returncode != 0 and "invalid primitive_object_runs" in bad.stderr
        encoded["primitive_object_runs"] = [[1, "left"], [1, "right"], [1, "left"]]
        metadata_path.write_text(json.dumps(encoded))
        packed = run(prefix, "--object-name", "left", "--output", packed_path)
        assert packed.returncode == 0, packed.stderr
        np.testing.assert_array_equal(np.array(Image.open(packed_path).convert("L")) == 255, object_pixels)

        words = np.fromfile(Path(str(prefix) + ".object_coverage.u32le"), dtype="<u4")
        assert words.size % 3 == 0
        records = words.reshape((-1, 3))
        expected_coverage = np.zeros(metadata["width"] * metadata["height"], dtype=np.uint32)
        selected_records = np.isin(records[:, 1], [0, 2])
        np.add.at(expected_coverage, records[selected_records, 0], records[selected_records, 2])
        expected_coverage = np.rint(expected_coverage.reshape((metadata["height"], metadata["width"])) / 16 * 255).astype(np.uint8)
        coverage_matte = root / "object-left-coverage.png"
        coverage = run(prefix, "--object-name", "left", "--coverage", "--output", coverage_matte)
        assert coverage.returncode == 0, coverage.stderr
        coverage_pixels = np.array(Image.open(coverage_matte).convert("L"))
        np.testing.assert_array_equal(coverage_pixels, expected_coverage)
        assert np.any((coverage_pixels > 0) & (coverage_pixels < 255)), "fixture should include fractional edge coverage"
        metadata_path.write_text(json.dumps(metadata))
        material_coverage = root / "base-coverage.png"
        by_material_coverage = run(prefix, "--material-name", "base", "--coverage", "--output", material_coverage)
        assert by_material_coverage.returncode == 0, by_material_coverage.stderr
        expected_material_coverage = np.zeros(metadata["width"] * metadata["height"], dtype=np.uint32)
        material_records = records[:, 1] == 0
        np.add.at(expected_material_coverage, records[material_records, 0], records[material_records, 2])
        expected_material_coverage = np.rint(expected_material_coverage.reshape((metadata["height"], metadata["width"])) / 16 * 255).astype(np.uint8)
        np.testing.assert_array_equal(np.array(Image.open(material_coverage).convert("L")), expected_material_coverage)

        overlay = root / "source.png"
        Image.new("RGB", (metadata["width"], metadata["height"]), (20, 80, 140)).save(overlay)
        source_bytes = overlay.read_bytes()
        overlaid = root / "outline.png"
        result = run(prefix, "--material-name", "base", "--overlay", overlay, "--output", overlaid)
        assert result.returncode == 0, result.stderr
        assert "outline_pixels=" in result.stdout
        assert overlay.read_bytes() == source_bytes, "overlay input must be preserved"
        original = np.full((metadata["height"], metadata["width"], 3), (20, 80, 140), dtype=np.uint8)
        selected = material_ids == 0
        up = np.zeros_like(selected); up[1:, :] = selected[:-1, :]
        down = np.zeros_like(selected); down[:-1, :] = selected[1:, :]
        left = np.zeros_like(selected); left[:, 1:] = selected[:, :-1]
        right = np.zeros_like(selected); right[:, :-1] = selected[:, 1:]
        edge = selected & ~(up & down & left & right)
        original[edge] = (255, 48, 48)
        np.testing.assert_array_equal(np.array(Image.open(overlaid).convert("RGB")), original)
        custom_outline = root / "custom-outline.png"
        custom = run(prefix, "--material-name", "base", "--overlay", overlay,
                     "--outline-color", "#00ff00", "--output", custom_outline)
        assert custom.returncode == 0, custom.stderr
        custom_pixels = np.array(Image.open(custom_outline).convert("RGB"))
        expected_custom = np.full_like(original, (20, 80, 140))
        expected_custom[edge] = (0, 255, 0)
        np.testing.assert_array_equal(custom_pixels, expected_custom)
        invalid_color = run(prefix, "--material-id", 0, "--overlay", overlay,
                            "--outline-color", "#GG0000", "--output", root / "invalid-color.png")
        assert invalid_color.returncode != 0
        mismatch_overlay = root / "wrong-size.png"
        Image.new("RGB", (metadata["width"] - 1, metadata["height"]), "blue").save(mismatch_overlay)
        mismatch_output = root / "must-not-exist.png"
        mismatch = run(prefix, "--material-id", 0, "--overlay", mismatch_overlay,
                       "--output", mismatch_output)
        assert mismatch.returncode != 0 and "overlay dimensions" in mismatch.stderr
        assert not mismatch_output.exists()
        assert run(prefix, "--material-id", 0, "--overlay", overlay, "--output", overlay).returncode != 0
        assert overlay.read_bytes() == source_bytes
        alpha_overlay = root / "alpha.png"
        Image.new("RGBA", (metadata["width"], metadata["height"]), (25, 50, 75, 91)).save(alpha_overlay)
        alpha_bytes = alpha_overlay.read_bytes()
        alpha_result_path = root / "alpha-outline.png"
        alpha_result = run(prefix, "--material-id", 0, "--overlay", alpha_overlay,
                           "--output", alpha_result_path)
        assert alpha_result.returncode == 0, alpha_result.stderr
        alpha_pixels = np.array(Image.open(alpha_result_path).convert("RGBA"))
        assert np.all(alpha_pixels[..., 3][edge] == 255), "outline must stay visible on transparent input"
        assert np.all(alpha_pixels[..., 3][~edge] == 91), "non-outline alpha must be preserved"
        assert tuple(alpha_pixels[selected][0, :3]) == (255, 48, 48)
        assert alpha_overlay.read_bytes() == alpha_bytes

        by_zero = root / "by-zero.png"
        result = run(prefix, "--material-id", 0, "--output", by_zero)
        assert result.returncode == 0, result.stderr
        np.testing.assert_array_equal(np.array(Image.open(by_zero)) == 255, material_ids == 0)
        assert np.any(name_pixels == 255) and np.any(name_pixels == 0), "ID 0 must differ from miss"

        many = root / "many.png"
        result = run(prefix, "--material-id", 0, "--material-id", 1, "--output", many)
        assert result.returncode == 0, result.stderr
        np.testing.assert_array_equal(np.array(Image.open(many)) == 255, hit)
        by_primitive = root / "primitives.png"
        result = run(prefix, "--primitive-id", 0, "--primitive-id", 1, "--output", by_primitive)
        assert result.returncode == 0, result.stderr
        np.testing.assert_array_equal(np.array(Image.open(by_primitive)) == 255, hit)
        hidden_primitive = root / "hidden-primitive.png"
        result = run(prefix, "--primitive-id", 2, "--output", hidden_primitive)
        assert result.returncode == 0, result.stderr
        assert "matched_pixels=0" in result.stdout
        assert not np.any(np.array(Image.open(hidden_primitive)))

        inverse = root / "inverse.png"
        result = run(prefix, "--material-id", 0, "--invert", "--output", inverse)
        assert result.returncode == 0, result.stderr
        np.testing.assert_array_equal(np.array(Image.open(inverse)) == 255, material_ids != 0)

        assert run(prefix, "--material-id", 2, "--output", root / "oor.png").returncode != 0
        assert run(prefix, "--primitive-id", -1, "--output", root / "oor-negative.png").returncode != 0
        assert run(prefix, "--primitive-id", 3, "--output", root / "oor-count.png").returncode != 0
        assert run(prefix, "--primitive-id", miss, "--output", root / "oor-primitive.png").returncode != 0
        assert run(prefix, "--material-name", "missing", "--output", root / "unknown.png").returncode != 0

        malformed_numbers = dict(metadata)
        malformed_numbers["width"] = 12.0
        metadata_path.write_text(json.dumps(malformed_numbers), encoding="utf-8")
        assert run(prefix, "--material-id", 0, "--output", root / "fractional-width.png").returncode != 0
        malformed_numbers = dict(metadata)
        malformed_numbers["primitive_count"] = True
        metadata_path.write_text(json.dumps(malformed_numbers), encoding="utf-8")
        assert run(prefix, "--primitive-id", 0, "--output", root / "boolean-count.png").returncode != 0
        malformed_numbers = dict(metadata)
        malformed_numbers["material_count"] = len(metadata["materials"]) + 1
        metadata_path.write_text(json.dumps(malformed_numbers), encoding="utf-8")
        mismatch_count = run(prefix, "--material-id", 0, "--output", root / "mismatched-material-count.png")
        assert mismatch_count.returncode != 0 and "material_count does not match material names" in mismatch_count.stderr
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        duplicated = dict(metadata)
        duplicated["materials"] = ["base", "base"]
        metadata_path.write_text(json.dumps(duplicated), encoding="utf-8")
        ambiguous = run(prefix, "--material-name", "base", "--output", root / "ambiguous.png")
        assert ambiguous.returncode != 0 and "ambiguous material name" in ambiguous.stderr
        old_metadata = dict(metadata)
        old_metadata.pop("primitive_count")
        metadata_path.write_text(json.dumps(old_metadata), encoding="utf-8")
        old_compat = run(prefix, "--primitive-id", 2, "--output", root / "old-hidden.png")
        assert old_compat.returncode == 0, old_compat.stderr
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        protected = root / "preserve.png"
        protected.write_bytes(b"keep this existing user file")
        assert run(prefix, "--material-id", 0, "--output", protected).returncode != 0
        assert protected.read_bytes() == b"keep this existing user file"
        assert run(prefix, "--material-id", 0, "--output", str(prefix) + ".material.u32le").returncode != 0

        bad_prefix = root / "bad"
        bad_meta = root / "bad.json"
        bad_meta.write_text("{", encoding="utf-8")
        assert run(bad_prefix, "--material-id", 0, "--output", root / "bad.png").returncode != 0
        Path(str(prefix) + ".primitive.u32le").write_bytes(b"short")
        assert run(prefix, "--material-id", 0, "--output", root / "corrupt.png").returncode != 0
        Path(str(prefix) + ".primitive.u32le").write_bytes(primitive_ids.astype("<u4").tobytes())
        Path(str(prefix) + ".material.u32le").write_bytes(b"short")
        assert run(prefix, "--primitive-id", 0, "--output", root / "corrupt-material.png").returncode != 0
    print("id_matte CLI passed: selection, hidden IDs, inversion, alpha overlay, validation, and input protection")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
