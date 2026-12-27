"""Check rt_aov crop pixels, IDs, coverage indexing, and metadata."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def read_pfm(path):
    with path.open("rb") as stream:
        assert stream.readline().strip() == b"PF"
        width, height = map(int, stream.readline().split())
        little = float(stream.readline()) < 0
        raw = stream.read()
    values = struct.unpack(("<" if little else ">") + "f" * (width * height * 3), raw)
    stride = width * 3
    top_down = tuple(value for y in range(height - 1, -1, -1)
                     for value in values[y * stride:(y + 1) * stride])
    return width, height, top_down


def read_ids(path):
    raw = path.read_bytes()
    assert len(raw) % 4 == 0
    return struct.unpack("<" + "I" * (len(raw) // 4), raw)


def crop_pixels(values, canvas_width, x, y, width, height):
    return tuple(value
                 for row in range(y, y + height)
                 for col in range(x, x + width)
                 for value in values[(row * canvas_width + col) * 3:
                                     (row * canvas_width + col + 1) * 3])


def coverage_records(path):
    raw = path.read_bytes()
    assert len(raw) % 12 == 0
    return [struct.unpack_from("<III", raw, offset) for offset in range(0, len(raw), 12)]


def run(exe, scene, prefix, *args):
    return subprocess.run([str(exe), str(scene), str(prefix), *args],
                          capture_output=True, text=True)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: aov_region_cli.py path/to/rt_aov")
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="rt-aov-region-") as temp:
        root = Path(temp)
        scene = root / "scene.rt"
        scene.write_text("\n".join((
            "size 9 7",
            "camera 0 0 4  0 0 0  0 1 0  42",
            "material red diffuse .7 .2 .1",
            "material light light 3 2 1",
            "sphere red -.25 .1 0 .7",
            "quad light -1.2 -1 -1  2.4 0 0  0 1.8 0",
            "")), encoding="utf-8")
        x, y, width, height = 2, 1, 4, 3
        full, crop, roi_full = root / "full", root / "crop", root / "roi-full"
        options = ("--object-coverage-grid", "2")
        result = run(exe, scene, full, *options)
        assert result.returncode == 0, result.stderr
        result = run(exe, scene, crop, *options, "--region", str(x), str(y),
                     str(width), str(height), "--region-output", "crop")
        assert result.returncode == 0, result.stderr
        result = run(exe, scene, roi_full, *options, "--region", str(x), str(y),
                     str(width), str(height), "--region-output", "full")
        assert result.returncode == 0, result.stderr

        full_meta = json.loads(Path(str(full) + ".json").read_text(encoding="utf-8"))
        crop_meta = json.loads(Path(str(crop) + ".json").read_text(encoding="utf-8"))
        assert (full_meta["width"], full_meta["height"]) == (9, 7)
        assert (crop_meta["width"], crop_meta["height"]) == (width, height)
        assert crop_meta["region_output"] == "crop"
        assert (crop_meta["canvas_width"], crop_meta["canvas_height"]) == (9, 7)
        assert crop_meta["region"] == {"x": x, "y": y, "width": width, "height": height}
        roi_full_meta = json.loads(Path(str(roi_full) + ".json").read_text(encoding="utf-8"))
        assert (roi_full_meta["width"], roi_full_meta["height"]) == (9, 7)
        assert roi_full_meta["region"] == {"x": x, "y": y, "width": width, "height": height}
        assert "region_output" not in roi_full_meta

        for suffix in (".depth.pfm", ".position.pfm", ".normal.pfm",
                       ".geometric_normal.pfm", ".albedo.pfm", ".uv.pfm"):
            full_w, full_h, full_values = read_pfm(Path(str(full) + suffix))
            crop_w, crop_h, crop_values = read_pfm(Path(str(crop) + suffix))
            assert (full_w, full_h) == (9, 7)
            assert (crop_w, crop_h) == (width, height)
            assert crop_values == crop_pixels(full_values, full_w, x, y, width, height), suffix
            roi_w, roi_h, roi_values = read_pfm(Path(str(roi_full) + suffix))
            assert (roi_w, roi_h) == (9, 7)
            for row in range(roi_h):
                for col in range(roi_w):
                    offset = 3 * (row * roi_w + col)
                    if x <= col < x + width and y <= row < y + height:
                        assert roi_values[offset:offset + 3] == full_values[offset:offset + 3]
                    else:
                        assert roi_values[offset:offset + 3] == (0.0, 0.0, 0.0)

        for suffix in (".material.u32le", ".primitive.u32le"):
            full_values, crop_values = read_ids(Path(str(full) + suffix)), read_ids(Path(str(crop) + suffix))
            expected = tuple(full_values[row * 9 + col]
                             for row in range(y, y + height)
                             for col in range(x, x + width))
            assert crop_values == expected, suffix
            roi_values = read_ids(Path(str(roi_full) + suffix))
            for row in range(7):
                for col in range(9):
                    index = row * 9 + col
                    if x <= col < x + width and y <= row < y + height:
                        assert roi_values[index] == full_values[index]
                    else:
                        assert roi_values[index] == 0xffffffff

        full_records = coverage_records(Path(str(full) + ".object_coverage.u32le"))
        crop_records = coverage_records(Path(str(crop) + ".object_coverage.u32le"))
        expected_records = sorted(((row - y) * width + col - x, primitive, count)
                                  for pixel, primitive, count in full_records
                                  for row, col in [(pixel // 9, pixel % 9)]
                                  if x <= col < x + width and y <= row < y + height)
        assert crop_records == expected_records
        expected_full_records = [(pixel, primitive, count)
                                 for pixel, primitive, count in full_records
                                 for row, col in [(pixel // 9, pixel % 9)]
                                 if x <= col < x + width and y <= row < y + height]
        assert coverage_records(Path(str(roi_full) + ".object_coverage.u32le")) == expected_full_records

        no_region = run(exe, scene, root / "missing-region", "--region-output", "crop")
        assert no_region.returncode != 0 and "requires --region" in no_region.stderr
        invalid = run(exe, scene, root / "invalid", "--region", "8", "6", "2", "2")
        assert invalid.returncode != 0 and "positive rectangle inside" in invalid.stderr
    print("rt_aov region CLI passed: all crop AOV pixels, IDs, coverage indices, and metadata match")


if __name__ == "__main__":
    main()
