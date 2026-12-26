"""Smoke test for rt_aov; pass the built executable as argv[1]."""
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def read_pfm(path):
    with path.open("rb") as f:
        magic = f.readline().strip()
        assert magic == b"PF", (path, magic)
        width, height = map(int, f.readline().split())
        scale = float(f.readline())
        assert scale != 0
        payload = f.read()
    count = width * height * 3
    assert len(payload) == count * 4, (path, len(payload), count * 4)
    values = struct.unpack(("<" if scale < 0 else ">") + str(count) + "f", payload)
    stride = width * 3
    top_down = tuple(v for y in range(height - 1, -1, -1)
                     for v in values[y * stride:(y + 1) * stride])
    return width, height, top_down


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: aov_cli.py path/to/rt_aov")
    exe = Path(sys.argv[1]).resolve()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="rt-aov-") as temp:
        temp = Path(temp)
        scene = temp / "partial.rt"
        opacity = temp / "opacity.pfm"
        albedo = temp / "albedo.pfm"
        scene.write_text("\n".join((
            "size 80 64",
            "camera 0 0 3  0 0 0  0 1 0  40",
            "material base diffuse 0.7 0.7 0.7",
            "material alpha diffuse 0.7 0.7 0.7",
            'object foreground_layer',
            f"albedo-map base {albedo.name}",
            f"opacity-map {opacity.name}",
            "sphere base 0 0.35 0 0.65",
            'object background_sphere',
            "quad alpha -1 0.3 1  2 0 0  0 1 0",
            "")), encoding="utf-8")
        opacity.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0.0, 0.0, 0.0))
        albedo.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0.5, 0.25, 1.0))
        prefix = temp / "new" / "nested" / "frame"
        render = subprocess.run([str(exe), str(scene), str(prefix)], check=True, capture_output=True, text=True)
        metadata = json.loads(Path(str(prefix) + ".json").read_text(encoding="utf-8"))
        width, height = metadata["width"], metadata["height"]
        summary = re.search(r"hit_pixels=(\d+) miss_pixels=(\d+)", render.stdout)
        assert summary, render.stdout
        assert int(summary.group(1)) > 0 and int(summary.group(2)) > 0
        assert int(summary.group(1)) + int(summary.group(2)) == width * height
        assert metadata["sampling"] == "one pinhole camera ray through each pixel center"
        assert metadata["miss_id"] == 0xffffffff
        assert metadata["id_format"].startswith("uint32 little-endian")
        assert metadata["materials"] == ["base", "alpha"]
        assert metadata["primitive_count"] == 2
        assert metadata["primitive_objects"] == ["foreground_layer", "background_sphere"]
        assert metadata["primitive_materials"] == [0, 1]
        assert metadata["object_coverage"] is None

        def ids(suffix):
            data = Path(str(prefix) + suffix).read_bytes()
            assert len(data) == width * height * 4
            return struct.unpack("<" + str(width * height) + "I", data)

        material = ids(".material.u32le")
        primitive = ids(".primitive.u32le")
        miss = metadata["miss_id"]
        assert any(i != miss for i in material) and any(i != miss for i in primitive)
        assert all((m == miss) == (p == miss) for m, p in zip(material, primitive))
        assert all(m < miss and p < miss for m, p in zip(material, primitive) if m != miss)
        assert set(material) == {0, miss} and set(primitive) == {0, miss}, "transparent front quad should expose only primitive/material zero"
        center_x = width // 2
        assert material[center_x] == 0, "transparent foreground should reveal the sphere on the upper row"
        assert material[(height - 1) * width + center_x] == miss, "lower row should see the background miss"

        depth = read_pfm(Path(str(prefix) + ".depth.pfm"))
        normal = read_pfm(Path(str(prefix) + ".normal.pfm"))
        uv = read_pfm(Path(str(prefix) + ".uv.pfm"))
        position = read_pfm(Path(str(prefix) + ".position.pfm"))
        geometric = read_pfm(Path(str(prefix) + ".geometric_normal.pfm"))
        albedo_image = read_pfm(Path(str(prefix) + ".albedo.pfm"))
        assert all((w, h) == (width, height) for w, h, _ in
                   (depth, normal, uv, position, geometric, albedo_image))
        for i, p in enumerate(primitive):
            d = depth[2][3 * i]
            n = normal[2][3 * i:3 * i + 3]
            if p == miss:
                assert d == 0 and n == (0.0, 0.0, 0.0)
                assert position[2][3 * i:3 * i + 3] == (0.0, 0.0, 0.0)
                assert geometric[2][3 * i:3 * i + 3] == (0.0, 0.0, 0.0)
                assert albedo_image[2][3 * i:3 * i + 3] == (0.0, 0.0, 0.0)
            else:
                assert d > 0
                assert abs(sum(c * c for c in n) - 1) < 2e-5
                gn = geometric[2][3 * i:3 * i + 3]
                assert abs(sum(c * c for c in gn) - 1) < 2e-5
                assert all(abs(a - b) < 2e-5 for a, b in zip(albedo_image[2][3 * i:3 * i + 3], (0.35, 0.175, 0.7)))
                assert position[2][3 * i:3 * i + 3] != (0.0, 0.0, 0.0)
        assert depth[2][3 * center_x] > 0
        assert depth[2][3 * ((height - 1) * width + center_x)] == 0
        material_path = Path(str(prefix) + ".material.u32le")
        output_suffixes = (".material.u32le", ".primitive.u32le", ".depth.pfm", ".position.pfm",
                           ".normal.pfm", ".geometric_normal.pfm", ".albedo.pfm", ".uv.pfm", ".json")
        existing_set = {suffix: Path(str(prefix) + suffix).read_bytes() for suffix in output_suffixes}
        blocked = subprocess.run([str(exe), str(scene), str(prefix)], capture_output=True, text=True)
        assert blocked.returncode != 0 and "refusing to overwrite existing AOV output" in blocked.stderr
        assert all(Path(str(prefix) + suffix).read_bytes() == data for suffix, data in existing_set.items())
        material_path.write_bytes(b"stale partial output")
        subprocess.run([str(exe), str(scene), str(prefix), "--overwrite"], check=True,
                       capture_output=True, text=True)
        assert len(material_path.read_bytes()) == width * height * 4

        overflow_scene = temp / "overflow.rt"
        overflow_scene.write_text("\n".join((
            "size 4 4",
            "camera 0 0 3  0 0 0  0 1 0  40",
            "material extreme light 1e39 1e39 1e39",
            "quad extreme -1 -1 0  2 0 0  0 2 0",
            "")), encoding="utf-8")
        overflow_prefix = temp / "overflow" / "frame"
        bad_float = subprocess.run([str(exe), str(overflow_scene), str(overflow_prefix)],
                                   capture_output=True, text=True)
        assert bad_float.returncode != 0 and "not representable as finite float32" in bad_float.stderr
        assert not any(Path(str(overflow_prefix) + suffix).exists() for suffix in output_suffixes)
        underflow_scene = temp / "underflow.rt"
        underflow_scene.write_text("\n".join((
            "size 4 4",
            "camera 0 0 3  0 0 0  0 1 0  40",
            "material tiny diffuse 1e-50 1e-50 1e-50",
            "sphere tiny 0 0 0 1",
            "")), encoding="utf-8")
        underflow_prefix = temp / "underflow" / "frame"
        tiny_float = subprocess.run([str(exe), str(underflow_scene), str(underflow_prefix)],
                                    capture_output=True, text=True)
        assert tiny_float.returncode != 0 and "underflows finite float32" in tiny_float.stderr
        assert not any(Path(str(underflow_prefix) + suffix).exists() for suffix in output_suffixes)
        subnormal_scene = temp / "subnormal.rt"
        subnormal_scene.write_text("\n".join((
            "size 4 4",
            "camera 0 0 3  0 0 0  0 1 0  40",
            "material tiny diffuse 1e-38 1e-38 1e-38",
            "sphere tiny 0 0 0 1",
            "")), encoding="utf-8")
        subnormal_prefix = temp / "subnormal" / "frame"
        subnormal = subprocess.run([str(exe), str(subnormal_scene), str(subnormal_prefix)],
                                   capture_output=True, text=True)
        assert subnormal.returncode == 0, subnormal.stderr
        tiny_values = read_pfm(Path(str(subnormal_prefix) + ".albedo.pfm"))[2]
        assert any(0 < value < 1e-37 for value in tiny_values), "representable subnormal albedo must be retained"
        print(f"rt_aov CLI passed: {width}x{height}, full-hit AOVs and output overwrite protection")


if __name__ == "__main__":
    main()
