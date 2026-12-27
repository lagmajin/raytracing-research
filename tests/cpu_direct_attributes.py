#!/usr/bin/env python3
"""Validate CPU G-buffer attributes and the opt-in textured direct reference."""
import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def run(command, expect_success=True):
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if expect_success and result.returncode:
        raise RuntimeError(f"command failed: {' '.join(map(str, command))}\n{result.stdout}\n{result.stderr}")
    if not expect_success and result.returncode == 0:
        raise RuntimeError(f"command unexpectedly succeeded: {' '.join(map(str, command))}")
    return result


def direct(exe, scene, output_dir, stem):
    pfm = output_dir / f"{stem}.pfm"
    tsv = output_dir / f"{stem}.tsv"
    result = run([str(exe), str(scene), "--dump-direct-attributes", str(pfm), str(tsv),
                  "--shadow-segment", "offset-origin"])
    rows = {}
    for line in tsv.read_text(encoding="ascii").splitlines():
        fields = line.split()
        if fields and fields[0].isdigit():
            if len(fields) != 7:
                raise RuntimeError(f"unexpected shadow row: {line}")
            key = tuple(map(int, fields[:3]))
            rows[key] = (int(fields[3]), int(fields[4]), float(fields[5]), int(fields[6]))
    if not rows:
        raise RuntimeError("attribute direct reference has no visibility rows")
    return read_pfm(pfm), rows, result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_hybrid_primary", type=pathlib.Path)
    parser.add_argument("--scene", type=pathlib.Path, default=ROOT / "tests/data/hybrid_attribute_triangle.rt")
    parser.add_argument("--multi-scene", type=pathlib.Path, default=ROOT / "tests/data/hybrid_attribute_multilight.rt")
    args = parser.parse_args()
    exe, scene, multi_scene = args.rt_hybrid_primary.resolve(), args.scene.resolve(), args.multi_scene.resolve()
    with tempfile.TemporaryDirectory(prefix="cpu-gbuffer-attributes-") as temp:
        work = pathlib.Path(temp)
        gbuffer = work / "cpu-gbuffer-v3.tsv"
        run([str(exe), str(scene), "--dump-gbuffer-reference", str(gbuffer)])
        lines = gbuffer.read_text(encoding="ascii").splitlines()
        expected_columns = (
            "columns x y primitive_id edge plane_fallback position_x position_y position_z ray_distance "
            "material_id geometric_nx geometric_ny geometric_nz shading_nx shading_ny shading_nz uv_u uv_v"
        )
        if lines[0] != "RT_GBUFFER_REFERENCE 3" or lines[2:6] != [
                "pixel_center 0.5 0.5", "row_order top_down", "depth_convention unit_camera_ray_distance",
                "miss_id 4294967295"] or lines[6] != expected_columns:
            raise RuntimeError("CPU G-buffer v3 header does not match the shared contract")
        rows = [line.split() for line in lines[7:]]
        if len(rows) != 64 * 64 or any(len(row) != 18 for row in rows):
            raise RuntimeError(f"expected 4096 G-buffer rows with 18 fields, got {len(rows)}")
        if any((int(row[0]), int(row[1])) != (index % 64, index // 64)
               for index, row in enumerate(rows)):
            raise RuntimeError("G-buffer rows are not in top-down pixel order")
        hits = [row for row in rows if int(row[2]) != 0xFFFFFFFF]
        triangle = [row for row in hits if int(row[2]) == 0]
        if len(triangle) < 100:
            raise RuntimeError("fixture has insufficient imported-triangle coverage")
        if len({tuple(round(float(v), 5) for v in row[13:16]) for row in triangle}) < 100:
            raise RuntimeError("fixture does not exercise interpolated shading normals")
        if len({tuple(round(float(v), 5) for v in row[16:18]) for row in triangle}) < 100:
            raise RuntimeError("fixture does not exercise asymmetric UV interpolation")
        for row in triangle:
            if int(row[9]) != 0 or float(row[8]) <= 0:
                raise RuntimeError("triangle material ID or ray distance is unexpected")
            if abs(sum(float(v) ** 2 for v in row[10:13]) - 1) > 1e-8:
                raise RuntimeError("geometric normal is not unit length")
            if abs(sum(float(v) ** 2 for v in row[13:16]) - 1) > 1e-8:
                raise RuntimeError("shading normal is not unit length")
        if any(int(row[2]) == 0xFFFFFFFF and
               (int(row[9]) != 0xFFFFFFFF or any(float(v) != 0 for v in row[5:9] + row[10:18]))
               for row in rows):
            raise RuntimeError("miss and ambiguous rows must use sentinel IDs and zero attributes")

        image, visibility, summary = direct(exe, multi_scene, work, "multi")
        light_ids = {key[2] for key in visibility}
        if light_ids != {2, 3} or not any(not value[0] for value in visibility.values()):
            raise RuntimeError(f"multi-light visibility rows missing one emitter or blocker: {light_ids}")
        if not np.isfinite(image).all() or not np.any(image):
            raise RuntimeError("attribute direct reference image is empty or non-finite")

        flat_scene = ROOT / "tests/data/nri_two_area_lights.rt"
        legacy_pfm, legacy_tsv = work / "legacy-flat.pfm", work / "legacy-flat.tsv"
        run([str(exe), str(flat_scene), "--dump-direct", str(legacy_pfm), str(legacy_tsv),
             "--shadow-segment", "offset-origin"])
        attributes_flat, _, _ = direct(exe, flat_scene, work, "attributes-flat")
        legacy_rows = [line for line in legacy_tsv.read_text(encoding="ascii").splitlines()
                       if line and line[0].isdigit()]
        attribute_rows = [line for line in (work / "attributes-flat.tsv").read_text(encoding="ascii").splitlines()
                          if line and line[0].isdigit()]
        np.testing.assert_array_equal(read_pfm(legacy_pfm), attributes_flat,
                                      err_msg="flat direct baseline changed")
        if legacy_rows != attribute_rows:
            raise RuntimeError("flat direct visibility baseline changed")

        # Run identical geometry and lighting with the texture removed and with
        # OBJ normals removed, isolating each supported attribute contribution.
        base_text = scene.read_text(encoding="ascii")
        obj_text = (scene.parent / "hybrid_attribute_triangle.obj").read_text(encoding="ascii")
        shutil.copy2(scene.parent / "hybrid_attribute_albedo.pfm", work / "hybrid_attribute_albedo.pfm")
        shutil.copy2(scene.parent / "hybrid_attribute_triangle.obj", work / "hybrid_attribute_triangle.obj")
        no_texture_text = base_text.replace("albedo-map textured hybrid_attribute_albedo.pfm\n", "")
        no_texture_text = no_texture_text.replace("uv-transform textured 1.25 0.75 0.13 0.21\n", "")
        (work / "no-texture.rt").write_text(no_texture_text + "quad lamp 0.15 1.28 1.1 0.75 0 0 0 -0.48 0\n", encoding="ascii")
        flat_obj = "\n".join(line for line in obj_text.splitlines() if not line.startswith("vn "))
        flat_obj = flat_obj.replace("f 1/1/1 2/2/2 3/3/3", "f 1/1 2/2 3/3") + "\n"
        (work / "flat.obj").write_text(flat_obj, encoding="ascii")
        flat_text = base_text.replace("hybrid_attribute_triangle.obj", "flat.obj")
        (work / "flat.rt").write_text(flat_text + "quad lamp 0.15 1.28 1.1 0.75 0 0 0 -0.48 0\n", encoding="ascii")
        no_texture_image, _, _ = direct(exe, work / "no-texture.rt", work, "no-texture")
        flat_image, _, _ = direct(exe, work / "flat.rt", work, "flat-normal")
        texture_delta = float(np.max(np.abs(image - no_texture_image)))
        normal_delta = float(np.max(np.abs(image - flat_image)))
        if texture_delta <= 1e-6 or normal_delta <= 1e-6:
            raise RuntimeError(f"texture or smooth-normal attribute had no image effect: {texture_delta}, {normal_delta}")
        for tag, directive, diagnostic in (
                ("normal-map", "normal-map hybrid_attribute_albedo.pfm\n", "normal maps"),
                ("opacity-map", "opacity-map hybrid_attribute_albedo.pfm\n", "opacity")):
            unsupported_scene = work / f"unsupported-{tag}.rt"
            unsupported_scene.write_text(base_text + directive, encoding="ascii")
            result = run([str(exe), str(unsupported_scene), "--dump-direct-attributes",
                          str(work / f"unsupported-{tag}.pfm"), str(work / f"unsupported-{tag}.tsv")],
                         expect_success=False)
            if diagnostic not in result.stderr:
                raise RuntimeError(f"{tag} should be explicitly rejected: {result.stderr}")
        print(f"v3_rows={len(rows)} triangle_rows={len(triangle)} lights={sorted(light_ids)} "
              f"texture_max_delta={texture_delta:.9g} smooth_normal_max_delta={normal_delta:.9g} "
              "normal_map=explicitly_rejected opacity_map=explicitly_rejected flat_baseline=exact")
        print(summary.strip())


if __name__ == "__main__":
    main()
