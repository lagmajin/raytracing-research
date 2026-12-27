#!/usr/bin/env python3
"""Check Vulkan multi-area-light sums and per-light visibility against CPU."""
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


def run(command: list[str], expect_success: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if expect_success and result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def visibility(path: Path) -> dict[tuple[int, int, int], int]:
    rows: dict[tuple[int, int, int], int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0].isdigit():
            key = (int(fields[0]), int(fields[1]), int(fields[2]))
            if key in rows:
                raise RuntimeError(f"duplicate visibility row {key} in {path}")
            rows[key] = int(fields[3])
    return rows


def blockers(path: Path) -> dict[tuple[int, int, int], tuple[int, float]]:
    rows: dict[tuple[int, int, int], tuple[int, float]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 6 and fields[0].isdigit():
            rows[(int(fields[0]), int(fields[1]), int(fields[2]))] = (int(fields[4]), float(fields[5]))
    return rows


def oversize_scene(source: Path, target: Path, light_count: int = 9) -> None:
    lines = source.read_text(encoding="utf-8").splitlines()
    lines[0] = "size 1024 1024"
    templates = [line for line in lines if line.startswith("quad lamp ")]
    if not templates:
        raise RuntimeError("multi-light fixture has no quad light template")
    light_lines = list(templates)
    while len(light_lines) < light_count:
        index = len(light_lines)
        x = -3.5 + (index - 2) * 0.5
        light_lines.append(f"quad lamp {x:.2f} 2 -0.7  0.4 0 0  0 0 0.4")
    nonlights = [line for line in lines if not line.startswith("quad lamp ")]
    target.write_text("\n".join(nonlights + light_lines[:light_count]) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--cpu-reference", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--segment", choices=("original", "offset-origin"), default="offset-origin")
    args = parser.parse_args()
    for name in ("probe", "vertex", "fragment", "compute", "cpu_reference"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    scene = ROOT / "tests/data/nri_two_area_lights.rt"
    cpu_pfm, cpu_tsv = output_dir / "cpu.pfm", output_dir / "cpu.tsv"
    gpu_pfm, gpu_tsv = output_dir / "gpu.pfm", output_dir / "gpu.tsv"
    run([str(args.cpu_reference), str(scene), "--dump-direct", str(cpu_pfm), str(cpu_tsv),
         "--shadow-segment", args.segment])
    output = run([str(args.probe), str(scene), str(args.vertex), str(args.fragment),
                  "--position-mode", "ray-plane", "--direct-shadow", str(args.compute),
                  str(gpu_pfm), str(gpu_tsv), "--shadow-segment", args.segment]).stdout

    cpu_rows, gpu_rows = visibility(cpu_tsv), visibility(gpu_tsv)
    cpu_blockers = blockers(cpu_tsv)
    cpu_image, gpu_image = read_pfm(str(cpu_pfm)), read_pfm(str(gpu_pfm))
    difference = np.abs(cpu_image - gpu_image)
    mismatches = [key for key in cpu_rows.keys() | gpu_rows.keys()
                  if cpu_rows.get(key) != gpu_rows.get(key)]
    endpoint_false_positives = [key for key in mismatches
                                if args.segment == "original" and cpu_rows.get(key) == 0
                                and cpu_blockers.get(key, (None, 0.0))[0] == key[2] and gpu_rows.get(key) == 1]
    other_mismatches = [key for key in mismatches if key not in endpoint_false_positives]
    light_ids = sorted({key[2] for key in gpu_rows})
    if len(light_ids) != 2:
        raise RuntimeError(f"expected visibility rows for 2 lights, got IDs {light_ids}")
    if other_mismatches or cpu_rows.keys() != gpu_rows.keys() or (
        not endpoint_false_positives and float(difference.max(initial=0.0)) > 5e-5
    ):
        raise RuntimeError(
            f"multi-light mismatch: keys={len(cpu_rows)}/{len(gpu_rows)} visibility={len(other_mismatches)} "
            f"pfm_max={float(difference.max(initial=0.0))}"
        )

    image_only_pfm = output_dir / "image-only.pfm"
    image_only_output = run([str(args.probe), str(scene), str(args.vertex), str(args.fragment),
                             "--position-mode", "ray-plane", "--direct-shadow", str(args.compute),
                             str(image_only_pfm), "--no-visibility", "--shadow-segment", args.segment]).stdout
    image_only = read_pfm(str(image_only_pfm))
    image_only_difference = np.abs(cpu_image - image_only)
    if float(image_only_difference.max(initial=0.0)) > 5e-5:
        raise RuntimeError(f"image-only output differs from CPU: max={float(image_only_difference.max())}")

    no_light = ROOT / "tests/data/nri_no_area_light.rt"
    rejected = run([str(args.probe), str(no_light), str(args.vertex), str(args.fragment),
                    "--position-mode", "ray-plane", "--direct-shadow", str(args.compute),
                    str(output_dir / "no-light.pfm"), str(output_dir / "no-light.tsv"),
                    "--shadow-segment", args.segment], expect_success=False)
    if rejected.returncode == 0 or "requires at least one area light" not in rejected.stderr:
        raise RuntimeError(f"no-light scene was not rejected with the expected diagnostic:\n{rejected.stderr}")
    no_light_diagnostic = rejected.stderr.strip()

    too_large = output_dir / "visibility-limit.rt"
    oversize_scene(scene, too_large)
    rejected = run([str(args.probe), str(too_large), str(args.vertex), str(args.fragment),
                    "--position-mode", "ray-plane", "--direct-shadow", str(args.compute),
                    str(output_dir / "oversize.pfm"), str(output_dir / "oversize.tsv"),
                    "--shadow-segment", args.segment], expect_success=False)
    if rejected.returncode == 0 or "visibility-table limit" not in rejected.stderr:
        raise RuntimeError(f"oversize output was not rejected with the expected diagnostic:\n{rejected.stderr}")

    report = {
        "segment": args.segment,
        "lights": light_ids,
        "cpu_visibility_rows": len(cpu_rows),
        "gpu_visibility_rows": len(gpu_rows),
        "visibility_mismatches": len(mismatches),
        "cpu_endpoint_false_positive_rows": [
            {"x": key[0], "y": key[1], "light_primitive_id": key[2],
             "blocker_t": cpu_blockers[key][1]}
            for key in endpoint_false_positives
        ],
        "pfm_max_abs": float(difference.max(initial=0.0)),
        "pfm_mean_abs": float(difference.mean()),
        "image_only_mode": image_only_output.splitlines()[0] if image_only_output else "",
        "image_only_pfm_max_abs_vs_cpu": float(image_only_difference.max(initial=0.0)),
        "no_light_diagnostic": no_light_diagnostic,
        "oversize_diagnostic": rejected.stderr.strip(),
        "probe_summary": output.splitlines()[0] if output else "",
    }
    report_path = output_dir / "multilight-summary.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"summary={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
