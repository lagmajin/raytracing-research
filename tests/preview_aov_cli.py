"""CLI checks for preview_aov; pass the built rt_aov executable as argv[1]."""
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
import preview_aov


def run_preview(prefix, output, depth_scale="linear", overwrite=False, depth_range=None,
                position_range=None):
    command = [sys.executable, str(ROOT / "tools" / "preview_aov.py"), str(prefix),
               "--output-dir", str(output), "--depth-scale", depth_scale]
    if overwrite:
        command.append("--overwrite")
    if depth_range is not None:
        command += ["--depth-range", *map(str, depth_range)]
    if position_range is not None:
        command += ["--position-range", *map(str, position_range)]
    return subprocess.run(command,
                          capture_output=True, text=True)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: preview_aov_cli.py path/to/rt_aov")
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="preview-aov-") as temp:
        root = Path(temp)
        scene = root / "test.rt"
        opacity = root / "opacity.pfm"
        albedo = root / "albedo.pfm"
        prefix = root / "generated" / "frame"
        output = root / "preview"
        scene.write_text("\n".join((
            "size 8 8",
            "camera 0 0 3  0 0 0  0 1 0  40",
            "material base diffuse 0.7 0.7 0.7",
            "material alpha diffuse 0.7 0.7 0.7",
            f"albedo-map base {albedo.name}",
            f"opacity-map {opacity.name}",
            "sphere base 0 0.35 0 0.65",
            "quad alpha -1 0.3 1  2 0 0  0 1 0",
            "")), encoding="utf-8")
        opacity.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0, 0, 0))
        albedo.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0.5, 0.25, 1.0))
        subprocess.run([str(exe), str(scene), str(prefix)], check=True, capture_output=True, text=True)
        result = run_preview(prefix, output)
        assert result.returncode == 0, result.stderr
        metadata = json.loads(Path(str(prefix) + ".json").read_text(encoding="utf-8"))
        w, h = metadata["width"], metadata["height"]
        images = {name: Image.open(output / f"{name}.png").convert("RGB")
                  for name in ("material", "primitive", "depth", "normal", "uv", "position",
                               "geometric_normal", "albedo")}
        assert all(image.size == (w, h) for image in images.values())
        with Image.open(output / "sheet.png") as sheet_file:
            sheet = sheet_file.convert("RGB")
        tiles_width = max(420, 2 * 8 + 3 * w + 2 * 12)
        tiles_height = 2 * 8 + 3 * (h + 22) + 2 * 12
        legend_height = 24 + 18 * ((len(metadata["materials"]) + 1) // 2)
        assert sheet.size == (tiles_width, tiles_height + legend_height)
        assert sheet.getpixel((8 + 5, tiles_height + 30)) == (255, 72, 72), "ID zero legend swatch must match the matte color"
        material = np.fromfile(Path(str(prefix) + ".material.u32le"), dtype="<u4").reshape(h, w)
        miss = metadata["miss_id"]
        center = (w // 2, 0)
        assert material[center[1], center[0]] == 0
        assert images["material"].getpixel(center) == (255, 72, 72), "ID zero must have a visible stable color"
        assert images["material"].getpixel((0, h - 1)) == (0, 0, 0), "miss must be black"
        assert images["primitive"].getpixel(center) == (255, 72, 72)
        assert images["depth"].getpixel(center) != (0, 0, 0)
        assert images["normal"].getpixel(center) != (0, 0, 0)
        assert images["uv"].getpixel(center) != (0, 0, 0)
        assert images["position"].getpixel(center) != (0, 0, 0)
        assert images["geometric_normal"].getpixel(center) != (0, 0, 0)
        expected_albedo = tuple(preview_aov._linear_to_srgb(np.array([[[0.35, 0.175, 0.7]]]))[0, 0])
        assert images["albedo"].getpixel(center) == expected_albedo
        outputs = [output / f"{name}.png" for name in
                   ("material", "primitive", "depth", "normal", "uv", "position", "geometric_normal", "albedo", "sheet")]
        existing_bytes = {path.name: path.read_bytes() for path in outputs}
        refused = run_preview(prefix, output)
        assert refused.returncode != 0 and "refusing to overwrite existing preview output" in refused.stderr
        assert all(path.read_bytes() == existing_bytes[path.name] for path in outputs)
        replaced = run_preview(prefix, output, overwrite=True)
        assert replaced.returncode == 0, replaced.stderr

        metadata_path = Path(str(prefix) + ".json")
        malformed = dict(metadata)
        malformed["width"] = float(w)
        metadata_path.write_text(json.dumps(malformed), encoding="utf-8")
        bad_metadata_output = root / "bad-metadata-preview"
        bad_metadata = run_preview(prefix, bad_metadata_output)
        assert bad_metadata.returncode != 0 and "must be JSON integers" in bad_metadata.stderr
        assert not bad_metadata_output.exists()
        empty_materials = dict(metadata)
        empty_materials["materials"] = []
        metadata_path.write_text(json.dumps(empty_materials), encoding="utf-8")
        empty_materials_output = root / "empty-materials-preview"
        empty_materials_result = run_preview(prefix, empty_materials_output)
        assert empty_materials_result.returncode != 0 and \
            "outside the metadata material range" in empty_materials_result.stderr
        assert not empty_materials_output.exists()
        bad_material_count = dict(metadata)
        bad_material_count["material_count"] = True
        metadata_path.write_text(json.dumps(bad_material_count), encoding="utf-8")
        bad_material_count_output = root / "bad-material-count-preview"
        bad_material_count_result = run_preview(prefix, bad_material_count_output)
        assert bad_material_count_result.returncode != 0 and \
            "material_count must be a nonnegative JSON integer" in bad_material_count_result.stderr
        assert not bad_material_count_output.exists()
        mismatch_material_count = dict(metadata)
        mismatch_material_count["material_count"] = len(metadata["materials"]) + 1
        metadata_path.write_text(json.dumps(mismatch_material_count), encoding="utf-8")
        mismatch_material_count_result = run_preview(prefix, root / "mismatch-material-count-preview")
        assert mismatch_material_count_result.returncode != 0 and \
            "material_count does not match material names" in mismatch_material_count_result.stderr
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        position_path = Path(str(prefix) + ".position.pfm")
        original_position_pfm = position_path.read_bytes()
        parts = original_position_pfm.split(b"\n", 3)
        header, payload = parts[:3], parts[3]
        position_path.write_bytes(b"\n".join(header) + b"\n" + struct.pack("<f", float("nan")) + payload[4:])
        nonfinite_output = root / "nonfinite-position-preview"
        nonfinite = run_preview(prefix, nonfinite_output)
        assert nonfinite.returncode != 0 and "position.pfm" in nonfinite.stderr and \
            "non-finite" in nonfinite.stderr
        assert not nonfinite_output.exists()
        position_path.write_bytes(original_position_pfm)

        primitive_path = Path(str(prefix) + ".primitive.u32le")
        original_primitive_ids = primitive_path.read_bytes()
        primitive_ids = np.frombuffer(original_primitive_ids, dtype="<u4").copy().reshape(h, w)
        primitive_ids[center[1], center[0]] = metadata["primitive_count"]
        primitive_path.write_bytes(primitive_ids.astype("<u4", copy=False).tobytes())
        bad_primitive_output = root / "bad-primitive-preview"
        bad_primitive = run_preview(prefix, bad_primitive_output)
        assert bad_primitive.returncode != 0 and "outside the metadata primitive range" in bad_primitive.stderr
        assert not bad_primitive_output.exists()
        primitive_path.write_bytes(original_primitive_ids)

        partial_output = root / "partial-preview"
        partial_output.mkdir()
        sentinel = partial_output / "material.png"
        sentinel.write_bytes(b"keep this existing preview")
        partial = run_preview(prefix, partial_output)
        assert partial.returncode != 0 and sentinel.read_bytes() == b"keep this existing preview"
        assert sorted(p.name for p in partial_output.iterdir()) == ["material.png"]

        # Equal-distance hits map safely to middle gray, while misses remain black.
        distances = np.array([[[4, 4, 4], [0, 0, 0]]], dtype=np.float32)
        masks = np.array([[False, True]])
        for mode in ("linear", "log"):
            preview = preview_aov._depth_preview(distances, masks, mode)
            assert tuple(preview[0, 0]) == (128, 128, 128)
            assert tuple(preview[0, 1]) == (0, 0, 0)
        fixed_distances = np.array([[[2, 2, 2], [4, 4, 4], [8, 8, 8], [0, 0, 0]]], dtype=np.float32)
        fixed_miss = np.array([[False, False, False, True]])
        fixed_linear = preview_aov._depth_preview(fixed_distances, fixed_miss, "linear", (2, 6))
        assert [int(fixed_linear[0, x, 0]) for x in range(4)] == [0, 128, 255, 0]
        fixed_log = preview_aov._depth_preview(fixed_distances, fixed_miss, "log", (2, 8))
        expected_mid = round((np.log1p(4) - np.log1p(2)) / (np.log1p(8) - np.log1p(2)) * 255)
        assert [int(fixed_log[0, x, 0]) for x in range(4)] == [0, expected_mid, 255, 0]
        positions = np.array([[[1, 2, 3], [3, 4, 5], [0, 0, 0]]], dtype=np.float32)
        position_miss = np.array([[False, False, True]])
        fixed_position = preview_aov._position_preview(positions, position_miss, (0, 4, 0, 4, 0, 4))
        assert tuple(fixed_position[0, 0]) == (64, 128, 191)
        assert tuple(fixed_position[0, 1]) == (191, 255, 255)
        assert tuple(fixed_position[0, 2]) == (0, 0, 0)
        assert preview_aov._position_label((-2, 2, -1, 3, -4, 4)) == \
            "Position X[-2,2] Y[-1,3] Z[-4,4]"
        fixed_output = root / "fixed-depth-preview"
        fixed_result = run_preview(prefix, fixed_output, "log", depth_range=(1, 20),
                                   position_range=(-2, 2, -2, 2, -2, 2))
        assert fixed_result.returncode == 0, fixed_result.stderr
        fixed_position_png = np.asarray(Image.open(fixed_output / "position.png").convert("RGB"))
        position_pfm = preview_aov.read_pfm(Path(str(prefix) + ".position.pfm"))
        expected_fixed_position = preview_aov._position_preview(
            position_pfm, material == miss, (-2, 2, -2, 2, -2, 2))
        assert np.array_equal(fixed_position_png, expected_fixed_position), \
            "CLI fixed world-space range must be applied to the position PNG"
        invalid_depth = run_preview(prefix, root / "invalid-depth-preview", depth_range=(10, 2))
        assert invalid_depth.returncode != 0 and not (root / "invalid-depth-preview").exists()
        invalid_position = run_preview(prefix, root / "invalid-position-preview",
                                       position_range=(-1, -1, -1, 1, -1, 1))
        assert invalid_position.returncode != 0 and not (root / "invalid-position-preview").exists()
        colors = preview_aov._id_colors(np.array([[1, 1, 2]], dtype=np.uint32), miss)
        assert tuple(colors[0, 0]) == tuple(colors[0, 1]) and tuple(colors[0, 2]) != (0, 0, 0)

        # Older five-channel metadata remains readable even if extra files exist.
        metadata_path = Path(str(prefix) + ".json")
        old_metadata = dict(metadata)
        old_metadata["files"] = {key: value for key, value in metadata["files"].items()
                                 if key not in ("position", "geometric_normal", "albedo")}
        old_metadata.pop("primitive_count", None)
        metadata_path.write_text(json.dumps(old_metadata), encoding="utf-8")
        old_output = root / "old-preview"
        old = run_preview(prefix, old_output)
        assert old.returncode == 0, old.stderr
        assert not (old_output / "position.png").exists()
        old_position_range_output = root / "old-position-range-preview"
        old_position_range = run_preview(prefix, old_position_range_output,
                                         position_range=(-2, 2, -2, 2, -2, 2))
        assert old_position_range.returncode != 0 and \
            "--position-range requires position/geometric_normal/albedo" in old_position_range.stderr
        assert not old_position_range_output.exists()
        with Image.open(old_output / "sheet.png") as old_sheet_file:
            old_sheet_size = old_sheet_file.size
        old_tiles_height = 2 * 8 + 2 * (h + 22) + 12
        assert old_sheet_size == (tiles_width, old_tiles_height + legend_height)
        metadata_path.write_text(json.dumps(metadata), encoding="utf-8")

        # Metadata dimensions are checked against every PFM before export.
        depth_path = Path(str(prefix) + ".depth.pfm")
        depth_path.write_bytes(b"PF\n7 8\n-1.0\n" + bytes(7 * 8 * 3 * 4))
        bad = run_preview(prefix, root / "bad-preview", "log")
        assert bad.returncode != 0 and "do not match metadata" in bad.stderr
    print("preview_aov CLI passed: PNG-set protection, eight-channel sheet, old metadata, and channel checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
