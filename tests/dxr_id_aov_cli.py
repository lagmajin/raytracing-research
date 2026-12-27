"""GPU smoke test for probe-7 ID sidecars; pass rt_dxr and rt_aov executables."""
import json
import math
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


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stderr or result.stdout or f"command failed: {command}")
    return result


def read_depth(path):
    with Path(path).open("rb") as stream:
        if stream.readline().strip() != b"PF":
            raise AssertionError(f"not a color PFM: {path}")
        width, height = map(int, stream.readline().split())
        scale = float(stream.readline())
        dtype = "<f4" if scale < 0 else ">f4"
        values = np.frombuffer(stream.read(), dtype=dtype).copy()
    if values.size != width * height * 3:
        raise AssertionError(f"unexpected PFM payload size: {path}")
    # PFM stores the last image row first; the sidecar IDs and DXR dispatch are top-down.
    return values.reshape((height, width, 3))[::-1, :, 0]


def compare_primary_distance(scene, cpu_prefix, raw, cpu_ids, width, height):
    camera = next(line.split() for line in scene.read_text(encoding="utf-8").splitlines()
                  if line.startswith("camera "))
    values = list(map(float, camera[1:]))
    eye = np.asarray(values[0:3])
    forward = np.asarray(values[3:6]) - eye
    forward /= np.linalg.norm(forward)
    world_up = np.asarray(values[6:9])
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    scale = math.tan(math.radians(values[9]) * 0.5)
    pixel_count = width * height
    # Probe 7 keeps the existing four-float4 raw contract. Its fourth plane's x
    # component is view-space depth, so divide by dot(cameraRay, forward) to
    # recover the unit-ray distance used by CPU rt_aov without adding a GPU ray.
    view_z = raw[12 * pixel_count:16 * pixel_count].reshape((pixel_count, 4))[:, 0]
    cpu_depth = read_depth(str(cpu_prefix) + ".depth.pfm").reshape(-1)
    hit = cpu_ids != np.uint32(0xffffffff)
    ray_distance = np.zeros(pixel_count, dtype=np.float64)
    for y in range(height):
        dy = (1 - 2 * (y + 0.5) / height) * scale * height / width
        for x in range(width):
            i = y * width + x
            if not hit[i]:
                continue
            dx = (2 * (x + 0.5) / width - 1) * scale
            direction = forward + right * dx + up * dy
            direction /= np.linalg.norm(direction)
            ray_distance[i] = float(view_z[i]) / float(np.dot(direction, forward))
    errors = np.abs(ray_distance[hit] - cpu_depth[hit])
    max_error = float(errors.max(initial=0.0))
    assert np.isfinite(errors).all(), "primary distance comparison produced non-finite values"
    assert max_error <= 5e-5, f"CPU/DXR primary distance differs by {max_error}"
    return int(hit.sum()), max_error


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: dxr_id_aov_cli.py path/to/rt_dxr path/to/rt_aov")
    dxr, cpu = (Path(value).resolve() for value in sys.argv[1:])
    with tempfile.TemporaryDirectory(prefix="dxr-id-aov-") as temporary:
        root = Path(temporary)
        scene = root / "scene.rt"
        scene.write_text("\n".join((
            "size 32 24",
            "camera 0 0 5  0 0 0  0 1 0  45",
            "material red diffuse .8 .1 .1",
            "material blue diffuse .1 .2 .8",
            "object hero",
            "sphere red -.8 0 0 .9",
            "object floor",
            "quad blue -2 -1 -1  4 0 0  0 2 0",
            "object hero",
            "sphere blue .9 .1 -.2 .65",
            "")), encoding="utf-8")
        cpu_prefix = root / "cpu"
        run([str(cpu), str(scene), str(cpu_prefix)])
        cpu_primitive_ids = np.fromfile(str(cpu_prefix) + ".primitive.u32le", dtype="<u4")
        max_primary_distance_error = 0.0
        for suffix, extra in (("inline", []), ("compact", ["--compact-faces"])):
            output = root / f"{suffix}.pfm"
            run([str(dxr), str(scene), str(output), "4", "987", "5",
                 "--probe", "7", "--no-stats", "--resident", "1", *extra])
            metadata = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
            assert metadata["primitive_count"] == 3
            assert metadata["primitive_objects"] == ["hero", "floor", "hero"]
            assert metadata["primitive_materials"] == [0, 1, 1]
            assert metadata["materials"] == ["red", "blue"]
            raw_path = Path(str(output) + ".aov.raw")
            pixel_count = 32 * 24
            assert raw_path.stat().st_size == pixel_count * 64
            raw = np.fromfile(raw_path, dtype="<f4")
            assert np.isfinite(raw).all()
            motion_yz = raw[12 * pixel_count:].reshape((pixel_count, 4))[:, 1:3]
            assert np.all(motion_yz == 0), "probe-7 raw motion fields must stay zero"
            hit_pixels, max_distance_error = compare_primary_distance(
                scene, cpu_prefix, raw, cpu_primitive_ids, 32, 24)
            assert hit_pixels > 0, "primary-distance comparison has no hit pixels"
            max_primary_distance_error = max(max_primary_distance_error, max_distance_error)
            for kind in ("primitive", "material"):
                cpu_ids = Path(str(cpu_prefix) + f".{kind}.u32le").read_bytes()
                dxr_ids = Path(str(output) + f".{kind}.u32le").read_bytes()
                assert dxr_ids == cpu_ids, f"{suffix}: CPU and DXR {kind} IDs differ"
                option, name = (("--object-name", "hero") if kind == "primitive"
                                else ("--material-name", "blue"))
                matte = root / f"{suffix}-{kind}.png"
                run([sys.executable, str(ROOT / "tools" / "id_matte.py"), str(output),
                     option, name, "--output", str(matte)])
                assert np.array(Image.open(matte).convert("L")).max() == 255
        center_outputs = []
        for suffix, option, reused, expected_queries in (
                ("center-reuse", "--camera-center", True, 32 * 24),
                ("center-inline", "--camera-center-no-reuse", False, 2 * 32 * 24)):
            output = root / f"{suffix}.pfm"
            run([str(dxr), str(scene), str(output), "1", "987", "5", "--probe", "7",
                 "--no-stats", "--resident", "1", option])
            metadata = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
            assert metadata["camera_center"] is True
            assert metadata["center_hit_reused"] is reused
            assert metadata["camera_sampler"] == "center"
            assert metadata["primary_intersection_queries"] == expected_queries
            assert metadata["spp"] == 1 and metadata["stats_enabled"] is False
            center_outputs.append((output, metadata))
        reused_output, reused_metadata = center_outputs[0]
        inline_output, inline_metadata = center_outputs[1]
        assert reused_output.read_bytes() == inline_output.read_bytes(), "center reuse changed beauty PFM"
        center_raw_delta = 0.0
        for suffix in (".aov.raw", ".primitive.u32le", ".material.u32le"):
            reused_bytes = Path(str(reused_output) + suffix).read_bytes()
            inline_bytes = Path(str(inline_output) + suffix).read_bytes()
            if suffix == ".aov.raw":
                reused_raw = np.frombuffer(reused_bytes, dtype="<f4")
                inline_raw = np.frombuffer(inline_bytes, dtype="<f4")
                center_raw_delta = float(np.max(np.abs(reused_raw-inline_raw)))
                assert center_raw_delta <= 5e-6, f"center reuse changed {suffix}: max delta {center_raw_delta}"
            else:
                assert reused_bytes == inline_bytes, f"center reuse changed {suffix}"
        for key in ("shadow_rays", "zero_skipped", "bounded_skipped", "bounce_rays"):
            assert reused_metadata.get(key) == inline_metadata.get(key), f"center reuse changed {key}"
        rejected_center = subprocess.run(
            [str(dxr), str(scene), str(root / "center-invalid.pfm"), "2", "987", "5",
             "--probe", "7", "--no-stats", "--resident", "1", "--camera-center"],
            capture_output=True, text=True)
        assert rejected_center.returncode != 0 and "exactly 1 spp" in rejected_center.stderr
        opacity = root / "opacity.pfm"
        opacity.write_bytes(b"PF\n1 1\n-1.0\n" + struct.pack("<3f", 0, 0, 0))
        alpha_scene = root / "alpha-scene.rt"
        alpha_scene.write_text("\n".join((
            "size 8 8", "camera 0 0 3 0 0 0 0 1 0 45", "material matte diffuse .5 .5 .5",
            f"opacity-map {opacity.name}", "sphere matte 0 0 0 1", "")), encoding="utf-8")
        rejected_output = root / "alpha.pfm"
        rejected = subprocess.run([str(dxr), str(alpha_scene), str(rejected_output), "1", "9", "2",
                                   "--probe", "7", "--no-stats", "--resident", "1"],
                                  capture_output=True, text=True)
        assert rejected.returncode != 0 and "ordinary opaque inline surface" in rejected.stderr
        assert not Path(str(rejected_output) + ".primitive.u32le").exists()
    print(f"DXR probe-7 ID/distance and center reuse passed: exact CPU IDs, max distance error {max_primary_distance_error:.8g}, "
          f"center primary queries 1536->768, exact beauty/ID parity, raw max delta {center_raw_delta:.8g}, "
          "compact-face parity, object/material matte, raw compatibility")


if __name__ == "__main__":
    main()
