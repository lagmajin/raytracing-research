#!/usr/bin/env python3
"""Check D3D12 multi-light visibility rows, image-only output, and preflight limits."""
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


def run(command: list[str], expect_success: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if expect_success and result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def read_rows(path: Path) -> dict[tuple[int, int, int], tuple[int, int, float, int]]:
    rows: dict[tuple[int, int, int], tuple[int, int, float, int]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if not fields or not fields[0].isdigit():
            continue
        if len(fields) != 7:
            raise RuntimeError(f"expected seven shared visibility columns, got {len(fields)}: {line}")
        key = (int(fields[0]), int(fields[1]), int(fields[2]))
        if key in rows:
            raise RuntimeError(f"duplicate visibility row {key} in {path}")
        rows[key] = (int(fields[3]), int(fields[4]), float(fields[5]), int(fields[6]))
    return rows


def make_oversize_scene(source: Path, target: Path) -> None:
    lines = source.read_text(encoding="ascii").splitlines()
    lines[0] = "size 1024 1024"
    light_lines = [line for line in lines if line.startswith("quad lamp ")]
    non_lights = [line for line in lines if not line.startswith("quad lamp ")]
    while len(light_lines) < 9:
        index = len(light_lines)
        x = -3.5 + (index - 2) * 0.5
        light_lines.append(f"quad lamp {x:.2f} 2 -0.7  0.4 0 0  0 0 0.4")
    target.write_text("\n".join(non_lights + light_lines[:9]) + "\n", encoding="ascii")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--cpu-reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "tests/data/nri_two_area_lights.rt")
    parser.add_argument("--nine-light-scene", type=Path, default=ROOT / "tests/data/dxr_multilight_nine_endpoints.rt")
    parser.add_argument("--other-light-blocker-scene", type=Path,
                        default=ROOT / "tests/data/dxr_other_light_blocker.rt")
    parser.add_argument("--no-light-scene", type=Path, default=ROOT / "tests/data/nri_no_area_light.rt")
    args = parser.parse_args()
    for name in ("probe", "vertex", "fragment", "compute", "cpu_reference", "scene", "nine_light_scene",
                 "other_light_blocker_scene", "no_light_scene"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise RuntimeError(f"use a fresh empty output directory: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    cpu_pfm, cpu_tsv = output_dir / "cpu.pfm", output_dir / "cpu.tsv"
    gpu_prefix = output_dir / "gpu"
    run([str(args.cpu_reference), str(args.scene), "--dump-direct", str(cpu_pfm), str(cpu_tsv),
         "--shadow-segment", "offset-origin"])
    gpu_run = run([str(args.probe), str(args.scene), str(args.vertex), str(args.fragment), str(args.compute),
                   "--shadow-segment", "offset-origin", "--output-prefix", str(gpu_prefix)])
    cpu_rows, gpu_rows = read_rows(cpu_tsv), read_rows(Path(str(gpu_prefix) + ".visibility.tsv"))
    cpu_image = read_pfm(str(cpu_pfm))
    gpu_image = read_pfm(str(gpu_prefix) + ".pfm")
    difference = np.abs(cpu_image - gpu_image)
    key_mismatches = sorted(cpu_rows.keys() ^ gpu_rows.keys())
    common_keys = cpu_rows.keys() & gpu_rows.keys()
    visibility_mismatches = [key for key in common_keys if cpu_rows[key][0] != gpu_rows[key][0]]
    blocker_mismatches = [key for key in common_keys if cpu_rows[key][1] != gpu_rows[key][1]]
    source_mismatches = [key for key in common_keys if cpu_rows[key][3] != gpu_rows[key][3]]
    max_blocker_t_error = max((abs(cpu_rows[key][2] - gpu_rows[key][2])
                               for key in common_keys if cpu_rows[key][0] == 0), default=0.0)
    if not cpu_rows or len({key[2] for key in cpu_rows}) != 2:
        raise RuntimeError(f"expected per-light CPU rows for two lights, got {len(cpu_rows)}")
    if key_mismatches or visibility_mismatches or blocker_mismatches or source_mismatches:
        raise RuntimeError(
            f"per-light record mismatch: keys={len(key_mismatches)} visibility={len(visibility_mismatches)} "
            f"blocker={len(blocker_mismatches)} source={len(source_mismatches)}"
        )
    if max_blocker_t_error > 3e-5 or float(difference.max(initial=0.0)) > 5e-5:
        raise RuntimeError(
            f"numeric mismatch: blocker_t={max_blocker_t_error} PFM={float(difference.max(initial=0.0))}"
        )

    image_only_prefix = output_dir / "image-only"
    run([str(args.probe), str(args.scene), str(args.vertex), str(args.fragment), str(args.compute),
         "--shadow-segment", "offset-origin", "--no-visibility", "--output-prefix", str(image_only_prefix)])
    image_only_tsv = Path(str(image_only_prefix) + ".visibility.tsv")
    if image_only_tsv.exists():
        raise RuntimeError("--no-visibility unexpectedly wrote a visibility TSV")
    image_only = read_pfm(str(image_only_prefix) + ".pfm")
    image_only_error = float(np.abs(image_only - gpu_image).max(initial=0.0))
    if image_only_error > 5e-5:
        raise RuntimeError(f"image-only PFM differs from diagnostic output: {image_only_error}")

    nine_cpu_prefix, nine_gpu_prefix = output_dir / "nine-cpu", output_dir / "nine-gpu"
    run([str(args.cpu_reference), str(args.nine_light_scene), "--dump-direct",
         str(nine_cpu_prefix) + ".pfm", str(nine_cpu_prefix) + ".tsv", "--shadow-segment", "offset-origin"])
    run([str(args.probe), str(args.nine_light_scene), str(args.vertex), str(args.fragment), str(args.compute),
         "--shadow-segment", "offset-origin", "--output-prefix", str(nine_gpu_prefix)])
    nine_cpu_rows = read_rows(Path(str(nine_cpu_prefix) + ".tsv"))
    nine_gpu_rows = read_rows(Path(str(nine_gpu_prefix) + ".visibility.tsv"))
    nine_common = nine_cpu_rows.keys() & nine_gpu_rows.keys()
    nine_keys_differ = nine_cpu_rows.keys() != nine_gpu_rows.keys()
    nine_record_mismatches = [key for key in nine_common
                              if nine_cpu_rows[key][0:2] != nine_gpu_rows[key][0:2] or
                              nine_cpu_rows[key][3] != nine_gpu_rows[key][3] or
                              abs(nine_cpu_rows[key][2] - nine_gpu_rows[key][2]) > 3e-5]
    nine_pfm_error = float(np.abs(
        read_pfm(str(nine_cpu_prefix) + ".pfm") - read_pfm(str(nine_gpu_prefix) + ".pfm")
    ).max(initial=0.0))
    if len({key[2] for key in nine_cpu_rows}) != 9 or nine_keys_differ or nine_record_mismatches or nine_pfm_error > 5e-5:
        raise RuntimeError(
            f"nine-light mismatch: rows={len(nine_cpu_rows)}/{len(nine_gpu_rows)} "
            f"records={len(nine_record_mismatches)} PFM={nine_pfm_error}"
        )

    nine_original_prefix = output_dir / "nine-original"
    original_run = run(
        [str(args.probe), str(args.nine_light_scene), str(args.vertex), str(args.fragment), str(args.compute),
         "--shadow-segment", "original", "--output-prefix", str(nine_original_prefix)],
        expect_success=False,
    )
    if original_run.returncode == 0 or "visibility_mismatches=9" not in original_run.stdout:
        raise RuntimeError(f"expected original-segment counterexample to be rejected:\n{original_run.stdout}")
    nine_original_rows = read_rows(Path(str(nine_original_prefix) + ".visibility.tsv"))
    endpoint_counterexamples = sorted(
        key for key in nine_original_rows.keys() & nine_gpu_rows.keys()
        if nine_original_rows[key][0:2] != nine_gpu_rows[key][0:2]
    )
    if (nine_original_rows.keys() != nine_gpu_rows.keys() or len(endpoint_counterexamples) != 9 or
            any(key[2] != 12 or nine_original_rows[key][0:2] != (0, 4) or
                nine_gpu_rows[key][0] != 1 or nine_gpu_rows[key][1] != 0xFFFFFFFF or
                nine_original_rows[key][3] != nine_gpu_rows[key][3]
                for key in endpoint_counterexamples)):
        raise RuntimeError(
            f"expected nine original-segment overlapping-emitter endpoint hits, got {endpoint_counterexamples}"
        )

    blocker_cpu_prefix = output_dir / "other-light-cpu"
    blocker_gpu_prefix = output_dir / "other-light-gpu"
    run([str(args.cpu_reference), str(args.other_light_blocker_scene), "--dump-direct",
         str(blocker_cpu_prefix) + ".pfm", str(blocker_cpu_prefix) + ".tsv", "--shadow-segment", "offset-origin"])
    run([str(args.probe), str(args.other_light_blocker_scene), str(args.vertex), str(args.fragment), str(args.compute),
         "--shadow-segment", "offset-origin", "--output-prefix", str(blocker_gpu_prefix)])
    blocker_cpu_rows = read_rows(Path(str(blocker_cpu_prefix) + ".tsv"))
    blocker_gpu_rows = read_rows(Path(str(blocker_gpu_prefix) + ".visibility.tsv"))
    center_key = (16, 12, 2)
    if center_key not in blocker_cpu_rows or center_key not in blocker_gpu_rows:
        raise RuntimeError(f"missing center far-light row {center_key}")
    if blocker_cpu_rows[center_key][0] != 0 or blocker_cpu_rows[center_key][1] != 1:
        raise RuntimeError(f"CPU far-light sample was not blocked by the near emitter: {blocker_cpu_rows[center_key]}")
    if blocker_gpu_rows[center_key][0] != 0 or blocker_gpu_rows[center_key][1] != 1:
        raise RuntimeError(f"DXR far-light sample was not blocked by the near emitter: {blocker_gpu_rows[center_key]}")
    if blocker_cpu_rows.keys() != blocker_gpu_rows.keys():
        raise RuntimeError("other-light blocker fixture has different CPU/DXR row keys")
    blocker_row_mismatches = [key for key in blocker_cpu_rows
                              if blocker_cpu_rows[key][0:2] != blocker_gpu_rows[key][0:2] or
                              blocker_cpu_rows[key][3] != blocker_gpu_rows[key][3] or
                              abs(blocker_cpu_rows[key][2] - blocker_gpu_rows[key][2]) > 3e-5]
    blocker_image_error = float(np.abs(
        read_pfm(str(blocker_cpu_prefix) + ".pfm") - read_pfm(str(blocker_gpu_prefix) + ".pfm")
    ).max(initial=0.0))
    if blocker_row_mismatches or blocker_image_error > 5e-5:
        raise RuntimeError(
            f"other-light blocker mismatch: rows={len(blocker_row_mismatches)} PFM={blocker_image_error}"
        )

    no_light = run([str(args.probe), str(args.no_light_scene), str(args.vertex), str(args.fragment), str(args.compute)],
                   expect_success=False)
    if no_light.returncode == 0 or "requires at least one area light" not in no_light.stderr:
        raise RuntimeError(f"missing no-light diagnostic:\n{no_light.stderr}")
    oversize = output_dir / "over-limit.rt"
    make_oversize_scene(args.scene, oversize)
    limited = run([str(args.probe), str(oversize), str(args.vertex), str(args.fragment), str(args.compute)],
                  expect_success=False)
    if limited.returncode == 0 or "visibility table exceeds 128 MiB" not in limited.stderr:
        raise RuntimeError(f"missing visibility-table limit diagnostic:\n{limited.stderr}")

    report = {
        "lights": sorted({key[2] for key in cpu_rows}),
        "cpu_visibility_rows": len(cpu_rows),
        "gpu_visibility_rows": len(gpu_rows),
        "visibility_key_mismatches": len(key_mismatches),
        "visibility_mismatches": len(visibility_mismatches),
        "blocker_id_mismatches": len(blocker_mismatches),
        "source_primitive_mismatches": len(source_mismatches),
        "max_blocker_t_error": max_blocker_t_error,
        "pfm_max_abs": float(difference.max(initial=0.0)),
        "image_only_pfm_max_abs": image_only_error,
        "nine_light_rows": len(nine_gpu_rows),
        "nine_light_record_mismatches": len(nine_record_mismatches),
        "nine_light_pfm_max_abs": nine_pfm_error,
        "original_endpoint_counterexamples": len(endpoint_counterexamples),
        "other_light_blocker_rows": len(blocker_gpu_rows),
        "other_light_center_blocker_id": blocker_gpu_rows[center_key][1],
        "other_light_blocker_row_mismatches": len(blocker_row_mismatches),
        "other_light_blocker_pfm_max_abs": blocker_image_error,
        "no_light_diagnostic": no_light.stderr.strip(),
        "over_limit_diagnostic": limited.stderr.strip(),
        "probe_summary": gpu_run.stdout.splitlines()[0] if gpu_run.stdout else "",
    }
    report_path = output_dir / "dxr-multilight-summary.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"summary={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
