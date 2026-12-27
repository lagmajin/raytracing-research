#!/usr/bin/env python3
"""Compare DXR hybrid direct shading with the CPU v3 texture reference."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n"
                           f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}")
    return result


def rows(path: Path) -> dict[tuple[int, int, int], tuple[int, int, float, int]]:
    lines = path.read_text(encoding="ascii").splitlines()
    if not lines or lines[0] != "RT_SHADOW_VISIBILITY 1":
        raise RuntimeError(f"invalid visibility header in {path}")
    result = {}
    for line in lines:
        values = line.split()
        if values and values[0].isdigit():
            if len(values) != 7:
                raise RuntimeError(f"invalid visibility row: {line}")
            key = tuple(map(int, values[:3]))
            if key in result:
                raise RuntimeError(f"duplicate visibility key: {key}")
            result[key] = (int(values[3]), int(values[4]), float(values[5]), int(values[6]))
    return result


def compare(cpu_rows, gpu_rows, cpu_image, gpu_image) -> dict:
    if cpu_rows.keys() != gpu_rows.keys():
        raise RuntimeError(f"visibility keys differ: CPU={len(cpu_rows)} DXR={len(gpu_rows)}")
    status = sum(cpu_rows[key][0] != gpu_rows[key][0] for key in cpu_rows)
    blocker = sum(cpu_rows[key][1] != gpu_rows[key][1] for key in cpu_rows)
    source = sum(cpu_rows[key][3] != gpu_rows[key][3] for key in cpu_rows)
    blocker_t = max((abs(cpu_rows[key][2] - gpu_rows[key][2])
                     for key in cpu_rows if cpu_rows[key][0] == 0), default=0.0)
    image_error = float(np.abs(cpu_image - gpu_image).max(initial=0.0))
    if status or blocker or source or blocker_t > 3e-5 or image_error > 5e-5:
        raise RuntimeError(f"direct attribute parity failed: rows={len(cpu_rows)} status={status} "
                           f"blocker={blocker} source={source} blocker_t={blocker_t} image={image_error}")
    return {"rows": len(cpu_rows), "visibility_mismatches": status, "blocker_id_mismatches": blocker,
            "source_id_mismatches": source, "blocker_t_max_abs": blocker_t, "pfm_max_abs": image_error}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--cpu-reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "tests/data/hybrid_attribute_multilight.rt")
    args = parser.parse_args()
    for name in ("probe", "vertex", "fragment", "compute", "cpu_reference", "scene"):
        setattr(args, name, getattr(args, name).resolve())
    output = args.output_dir.resolve()
    if output.exists() and any(output.iterdir()):
        raise RuntimeError(f"use a fresh empty output directory: {output}")
    output.mkdir(parents=True, exist_ok=True)
    cpu_pfm, cpu_tsv = output / "cpu.pfm", output / "cpu.tsv"
    run([str(args.cpu_reference), str(args.scene), "--dump-direct-attributes", str(cpu_pfm), str(cpu_tsv),
         "--shadow-segment", "offset-origin"])
    cpu_records, cpu_image = rows(cpu_tsv), read_pfm(cpu_pfm)
    if {key[2] for key in cpu_records} != {2, 3}:
        raise RuntimeError("CPU fixture did not emit both area-light IDs")

    report = {}
    images = {}
    for mode, extra in (("raster", []), ("full-primary", ["--full-primary"])):
        prefix = output / mode
        result = run([str(args.probe), str(args.scene), str(args.vertex), str(args.fragment), str(args.compute),
                      *extra, "--shadow-segment", "offset-origin", "--output-prefix", str(prefix)])
        gpu_records = rows(Path(str(prefix) + ".visibility.tsv"))
        gpu_image = read_pfm(str(prefix) + ".pfm")
        report[mode] = compare(cpu_records, gpu_records, cpu_image, gpu_image)
        report[mode]["probe_summary"] = result.stdout.splitlines()[0] if result.stdout else ""
        images[mode] = gpu_image
    mode_error = float(np.abs(images["raster"] - images["full-primary"]).max(initial=0.0))
    if mode_error > 5e-5:
        raise RuntimeError(f"raster/full-primary PFM mismatch: {mode_error}")
    report["raster_vs_full_primary_pfm_max_abs"] = mode_error
    report["texture_sampling"] = "repeat bilinear LOD0 via explicit four-texel loads"
    (output / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
