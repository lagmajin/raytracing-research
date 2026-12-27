#!/usr/bin/env python3
"""Compare D3D raster and ray-query G-buffer attributes with the CPU v3 reference."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402

FIELDS = (
    "x", "y", "primitive_id", "edge", "plane_fallback", "position_x", "position_y", "position_z",
    "ray_distance", "material_id", "geometric_nx", "geometric_ny", "geometric_nz", "shading_nx",
    "shading_ny", "shading_nz", "uv_u", "uv_v",
)
FLOAT_GROUPS = {
    "position": (5, 6, 7),
    "distance": (8,),
    "geometric_normal": (10, 11, 12),
    "shading_normal": (13, 14, 15),
    "uv": (16, 17),
}


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def read_gbuffer(path: Path) -> tuple[tuple[int, int], dict[tuple[int, int], list[float]]]:
    lines = path.read_text(encoding="ascii").splitlines()
    if not lines or lines[0] != "RT_GBUFFER_REFERENCE 3":
        raise RuntimeError(f"expected RT_GBUFFER_REFERENCE 3 in {path}")
    size = next(line for line in lines if line.startswith("size ")).split()
    dimensions = (int(size[1]), int(size[2]))
    columns = next(line for line in lines if line.startswith("columns ")).split()[1:]
    if tuple(columns) != FIELDS:
        raise RuntimeError(f"unexpected v3 columns in {path}: {columns}")
    start = lines.index("columns " + " ".join(FIELDS)) + 1
    rows: dict[tuple[int, int], list[float]] = {}
    for line in lines[start:]:
        values = line.split()
        if len(values) != len(FIELDS):
            raise RuntimeError(f"malformed v3 row in {path}: {line}")
        key = (int(values[0]), int(values[1]))
        if key in rows:
            raise RuntimeError(f"duplicate pixel row {key} in {path}")
        rows[key] = [float(value) for value in values]
    if len(rows) != dimensions[0] * dimensions[1]:
        raise RuntimeError(f"expected one row per pixel in {path}, got {len(rows)}")
    return dimensions, rows


def compare(cpu: dict[tuple[int, int], list[float]], gpu: dict[tuple[int, int], list[float]], allow_fallback: bool) -> dict:
    if cpu.keys() != gpu.keys():
        raise RuntimeError(f"pixel keys differ: cpu={len(cpu)} gpu={len(gpu)}")
    result = {"cpu_hits": 0, "gpu_hits": 0, "fallback_rows": 0, "id_mismatches": 0,
              "material_mismatches": 0, "max_error": {name: 0.0 for name in FLOAT_GROUPS},
              "over_3e-5": {name: 0 for name in FLOAT_GROUPS}}
    for key, cpu_row in cpu.items():
        gpu_row = gpu[key]
        cpu_hit = int(cpu_row[2]) != 0xFFFFFFFF
        gpu_hit = int(gpu_row[2]) != 0xFFFFFFFF
        result["cpu_hits"] += cpu_hit
        result["gpu_hits"] += gpu_hit
        fallback = bool(int(gpu_row[3]) or int(gpu_row[4]))
        result["fallback_rows"] += fallback
        if fallback:
            if not allow_fallback or int(gpu_row[2]) != 0xFFFFFFFF or int(gpu_row[9]) != 0xFFFFFFFF:
                result["id_mismatches"] += 1
            continue
        if int(cpu_row[2]) != int(gpu_row[2]):
            result["id_mismatches"] += 1
            continue
        if not cpu_hit:
            continue
        if int(cpu_row[9]) != int(gpu_row[9]):
            result["material_mismatches"] += 1
        for name, indices in FLOAT_GROUPS.items():
            error = max(abs(cpu_row[index] - gpu_row[index]) for index in indices)
            result["max_error"][name] = max(result["max_error"][name], error)
            result["over_3e-5"][name] += error > 3e-5
    if result["id_mismatches"] or result["material_mismatches"] or any(result["over_3e-5"].values()):
        raise RuntimeError(f"G-buffer v3 comparison failed: {result}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--cpu-reference", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "tests/data/hybrid_attribute_triangle.rt")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    for name in ("probe", "vertex", "fragment", "compute", "cpu_reference", "scene"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise RuntimeError(f"use a fresh empty output directory: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    cpu_tsv = output_dir / "cpu.tsv"
    run([str(args.cpu_reference), str(args.scene), "--dump-gbuffer-reference", str(cpu_tsv)])
    mode_results = {}
    images = {}
    for mode, options in (("raster", []), ("full-primary", ["--full-primary"])):
        prefix = output_dir / mode
        gbuffer_path = output_dir / f"{mode}.tsv"
        result = run([str(args.probe), str(args.scene), str(args.vertex), str(args.fragment), str(args.compute),
                      *options, "--shadow-segment", "offset-origin", "--dump-gbuffer-reference", str(gbuffer_path),
                      "--output-prefix", str(prefix)])
        dimensions, cpu_rows = read_gbuffer(cpu_tsv)
        gpu_dimensions, gpu_rows = read_gbuffer(gbuffer_path)
        if dimensions != gpu_dimensions:
            raise RuntimeError(f"dimensions differ: cpu={dimensions} gpu={gpu_dimensions}")
        mode_results[mode] = compare(cpu_rows, gpu_rows, allow_fallback=(mode == "raster"))
        mode_results[mode]["probe_summary"] = result.stdout.splitlines()[0] if result.stdout else ""
        images[mode] = read_pfm(str(prefix) + ".pfm")
    image_error = float(np.abs(images["raster"] - images["full-primary"]).max(initial=0.0))
    if image_error > 5e-5:
        raise RuntimeError(f"raster/full-primary direct image differs by {image_error}")
    report = {"cpu_vs_dxr": mode_results, "raster_vs_full_primary_pfm_max_abs": image_error,
              "note": "The probe records raw UV but does not sample the fixture albedo map in its direct-light image."}
    path = output_dir / "dxr-gbuffer-v3-summary.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"summary={path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
