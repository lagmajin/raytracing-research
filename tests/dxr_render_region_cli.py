"""Check DXR render-region parity against a full-frame render."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def read_pfm(path):
    raw = path.read_bytes()
    header = raw.split(b"\n", 3)
    if len(header) != 4 or header[0] != b"PF":
        raise AssertionError("expected RGB PFM")
    width, height = map(int, header[1].split())
    little = float(header[2]) < 0
    values = struct.unpack(("<" if little else ">") + "f" * (width * height * 3), header[3])
    # PFM rows are stored bottom-to-top; region coordinates are top-to-bottom.
    row = width * 3
    values = tuple(value for y in range(height - 1, -1, -1) for value in values[y * row:(y + 1) * row])
    return width, height, values


def render(exe, scene, output, *options):
    return subprocess.run([str(exe), str(scene), str(output), "4", "8142", "4", *options],
                          capture_output=True, text=True)


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: render_region_cli.py path/to/rt_dxr")
    exe = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="render-region-") as temp:
        root = Path(temp)
        scene = root / "scene.rt"
        scene.write_text("\n".join((
            "size 20 14",
            "camera 0 0 4  0 0 0  0 1 0  45",
            "material red diffuse .7 .2 .1",
            "material floor light 3 1 .5",
            "object hero",
            "sphere red -.4 .2 0 .8",
            "object floor",
            "quad floor -2 -1 -1  4 0 0  0 2 0",
            "")), encoding="utf-8")
        full = root / "full.pfm"
        region = root / "region.pfm"
        p = render(exe, scene, full)
        if p.returncode:
            raise AssertionError(p.stderr)
        p = render(exe, scene, region, "--region", "4", "3", "9", "6")
        if p.returncode:
            raise AssertionError(p.stderr)
        full_w, full_h, full_pixels = read_pfm(full)
        region_w, region_h, region_pixels = read_pfm(region)
        assert (region_w, region_h) == (full_w, full_h) == (20, 14)
        assert any(region_pixels), "region test needs visible nonzero radiance"
        for y in range(full_h):
            for x in range(full_w):
                offset = 3 * (y * full_w + x)
                actual = region_pixels[offset:offset + 3]
                if 4 <= x < 13 and 3 <= y < 9:
                    assert actual == full_pixels[offset:offset + 3], (x, y, actual, full_pixels[offset:offset + 3])
                else:
                    assert actual == (0.0, 0.0, 0.0), (x, y, actual)
        metadata = json.loads(Path(str(region) + ".json").read_text(encoding="utf-8"))
        assert metadata["region"] == {"x": 4, "y": 3, "width": 9, "height": 6}

        # Probe 7 keeps its full-frame guide layout and marks unrendered IDs as misses.
        probe_full, probe_region = root / "probe-full.pfm", root / "probe-region.pfm"
        for output, options in ((probe_full, ()), (probe_region, ("--region", "4", "3", "9", "6"))):
            result = render(exe, scene, output, "--probe", "7", "--no-stats", "--resident", "1", *options)
            assert result.returncode == 0, result.stderr
        for kind in ("primitive", "material"):
            full_ids = struct.unpack("<280I", Path(str(probe_full) + f".{kind}.u32le").read_bytes())
            region_ids = struct.unpack("<280I", Path(str(probe_region) + f".{kind}.u32le").read_bytes())
            for y in range(14):
                for x in range(20):
                    i = y * 20 + x
                    assert region_ids[i] == (full_ids[i] if 4 <= x < 13 and 3 <= y < 9 else 0xffffffff)
        assert Path(str(probe_region) + ".aov.raw").stat().st_size == 20 * 14 * 64

        probe_crop = root / "probe-crop.pfm"
        result = render(exe, scene, probe_crop, "--probe", "7", "--no-stats", "--resident", "1",
                        "--region", "4", "3", "9", "6", "--region-output", "crop")
        assert result.returncode == 0, result.stderr
        crop_meta = json.loads(Path(str(probe_crop) + ".json").read_text(encoding="utf-8"))
        assert (crop_meta["width"], crop_meta["height"]) == (9, 6)
        assert crop_meta["region_output"] == "crop"
        assert (crop_meta["canvas_width"], crop_meta["canvas_height"]) == (20, 14)
        assert crop_meta["region"] == {"x": 4, "y": 3, "width": 9, "height": 6}
        _, _, full_beauty = read_pfm(probe_full)
        crop_w, crop_h, crop_beauty = read_pfm(probe_crop)
        assert (crop_w, crop_h) == (9, 6)
        for y in range(crop_h):
            for x in range(crop_w):
                crop_offset = 3 * (y * crop_w + x)
                full_offset = 3 * ((y + 3) * 20 + x + 4)
                assert crop_beauty[crop_offset:crop_offset + 3] == full_beauty[full_offset:full_offset + 3]
        for kind in ("primitive", "material"):
            full_ids = struct.unpack("<280I", Path(str(probe_full) + f".{kind}.u32le").read_bytes())
            crop_ids = struct.unpack("<54I", Path(str(probe_crop) + f".{kind}.u32le").read_bytes())
            expected = tuple(full_ids[(y + 3) * 20 + x + 4] for y in range(6) for x in range(9))
            assert crop_ids == expected, kind
        full_raw = Path(str(probe_full) + ".aov.raw").read_bytes()
        crop_raw = Path(str(probe_crop) + ".aov.raw").read_bytes()
        assert len(full_raw) == 20 * 14 * 64
        assert len(crop_raw) == 9 * 6 * 64
        for plane in range(4):
            for y in range(6):
                crop_start = (plane * 9 * 6 + y * 9) * 16
                full_start = (plane * 20 * 14 + (y + 3) * 20 + 4) * 16
                assert crop_raw[crop_start:crop_start + 9 * 16] == \
                       full_raw[full_start:full_start + 9 * 16]

        guide = root / "guide"
        guided = root / "guided.pfm"
        result = render(exe, scene, guided, "--region", "4", "3", "9", "6", "--denoise-aov", str(guide))
        assert result.returncode == 0, result.stderr
        for name in ("albedo", "normal"):
            _, _, values = read_pfm(Path(str(guide) + f".{name}.pfm"))
            for y in range(14):
                for x in range(20):
                    if not (4 <= x < 13 and 3 <= y < 9):
                        assert values[3*(y*20+x):3*(y*20+x)+3] == (0.0, 0.0, 0.0)

        for args in (("--region", "-1", "0", "3", "3"),
                     ("--region", "19", "13", "2", "2")):
            invalid = render(exe, scene, root / "invalid.pfm", *args)
            assert invalid.returncode != 0 and "positive rectangle" in invalid.stderr
        print("render-region CLI passed: beauty and probe-7 crop outputs match full-frame ROI; invalid bounds rejected")


if __name__ == "__main__":
    main()
