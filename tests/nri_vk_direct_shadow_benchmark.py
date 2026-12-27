#!/usr/bin/env python3
"""Alternate Vulkan raster+shadow and full primary-ray shadow timings."""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str]) -> str:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result.stdout + result.stderr


def benchmark_results(output: str, iterations: int) -> tuple[dict[str, list[float]], float, dict[str, float], int, list[dict[str, float | str | int]]]:
    workload: dict[str, list[float]] = {"hybrid": [], "full-ray": []}
    cpu_prepare: dict[str, float] = {}
    as_build_ms: float | None = None
    repeats: int | None = None
    raw_samples: list[dict[str, float | str | int]] = []
    for line in output.splitlines():
        if line.startswith("direct_prepare "):
            fields = dict(item.split("=", 1) for item in line.split()[1:])
            cpu_prepare[fields["mode"]] = float(fields["cpu_ms"])
        elif line.startswith("gpu_as_build_ms="):
            fields = dict(item.split("=", 1) for item in line.split())
            as_build_ms = float(fields["gpu_as_build_ms"])
        elif line.startswith("gpu_timing_sample "):
            fields = dict(item.split("=", 1) for item in line.split()[1:])
            mode = fields["mode"]
            workload[mode].append(float(fields["workload_ms"]))
            sample_repeats = int(fields["repeats"])
            if repeats is None:
                repeats = sample_repeats
            elif repeats != sample_repeats:
                raise RuntimeError(f"inconsistent repeat count in benchmark output:\n{output}")
            raw_samples.append({"pair": int(fields["pair"]), "mode": mode, "repeats": sample_repeats,
                                "total_ms": float(fields["total_ms"]),
                                "workload_ms": float(fields["workload_ms"])})
    if as_build_ms is None or repeats is None or len(raw_samples) != 2 * iterations or set(cpu_prepare) != {"hybrid", "full-ray"}:
        raise RuntimeError(f"incomplete benchmark output:\n{output}")
    return workload, as_build_ms, cpu_prepare, repeats, raw_samples


def visibility(path: Path) -> dict[tuple[int, int, int], int]:
    records: dict[tuple[int, int, int], int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0].isdigit():
            records[(int(fields[0]), int(fields[1]), int(fields[2]))] = int(fields[3])
    return records


def summary(values: list[float]) -> dict[str, float | int]:
    return {
        "samples": len(values),
        "median_ms": statistics.median(values),
        "mean_ms": statistics.fmean(values),
        "min_ms": min(values),
        "max_ms": max(values),
    }


def scene_at_size(source: Path, target: Path, width: int, height: int) -> None:
    lines = source.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("size "):
            lines[index] = f"size {width} {height}"
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
    raise RuntimeError(f"scene has no size directive: {source}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--cpu-reference", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "scenes/triangles.rt")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=7)
    parser.add_argument("--repeats", type=int, default=32,
                        help="dispatches per timed mode sample in the same command buffer")
    parser.add_argument("--segment", choices=("original", "offset-origin"), default="original")
    args = parser.parse_args()
    if args.iterations < 3 or args.repeats < 1:
        parser.error("--iterations must be at least 3 and --repeats at least 1")

    for name in ("probe", "vertex", "fragment", "compute", "cpu_reference", "scene"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "device_timing": "Vulkan timestamp query in one process; one BLAS/TLAS and PSO set shared by both modes; host readback excluded",
        "order": "two warm-up pairs followed by alternating AB/BA measured pairs",
        "iterations_per_mode": args.iterations,
        "dispatches_per_timed_sample": args.repeats,
        "shadow_segment": args.segment,
        "sizes": {},
    }

    for width, height in ((64, 64), (512, 384)):
        tag = f"{width}x{height}"
        scene_path = output_dir / f"triangles-{tag}.rt"
        scene_at_size(args.scene, scene_path, width, height)
        cpu_pfm = output_dir / f"{tag}-cpu.pfm"
        cpu_tsv = output_dir / f"{tag}-cpu.tsv"
        run([str(args.cpu_reference), str(scene_path), "--dump-direct", str(cpu_pfm), str(cpu_tsv)])

        hybrid_pfm = output_dir / f"{tag}-hybrid.pfm"
        hybrid_tsv = output_dir / f"{tag}-hybrid.tsv"
        full_pfm = output_dir / f"{tag}-full-ray.pfm"
        full_tsv = output_dir / f"{tag}-full-ray.tsv"
        output = run([
            str(args.probe), str(scene_path), str(args.vertex), str(args.fragment),
            "--position-mode", "ray-plane", "--direct-shadow", str(args.compute),
            str(hybrid_pfm), str(hybrid_tsv), "--shadow-segment", args.segment,
            "--direct-benchmark", str(args.iterations),
            str(full_pfm), str(full_tsv), "--benchmark-repeats", str(args.repeats),
        ])
        workload, as_build_ms, cpu_prepare, repeats, raw_samples = benchmark_results(output, args.iterations)

        cpu_image = read_pfm(str(cpu_pfm))
        mode_results: dict[str, object] = {}
        final_outputs = {"hybrid": (hybrid_pfm, hybrid_tsv), "full-ray": (full_pfm, full_tsv)}
        for mode, (gpu_pfm, gpu_tsv) in final_outputs.items():
            gpu_image = read_pfm(str(gpu_pfm))
            difference = np.abs(cpu_image - gpu_image)
            cpu_mask, gpu_mask = visibility(cpu_tsv), visibility(gpu_tsv)
            mode_results[mode] = {
                "workload": summary(workload[mode]),
                "as_build_ms": as_build_ms,
                "cpu_prepare_ms": cpu_prepare[mode],
                "dispatches_per_timed_sample": repeats,
                "visibility_rows": len(gpu_mask),
                "visibility_mismatches_vs_cpu": sum(cpu_mask.get(key) != value for key, value in gpu_mask.items())
                + sum(key not in gpu_mask for key in cpu_mask),
                "pfm_max_abs_vs_cpu": float(difference.max(initial=0.0)),
                "pfm_mean_abs_vs_cpu": float(difference.mean()),
            }
        hybrid_pfm, hybrid_tsv = final_outputs["hybrid"]
        full_pfm, full_tsv = final_outputs["full-ray"]
        hybrid_image, full_image = read_pfm(str(hybrid_pfm)), read_pfm(str(full_pfm))
        mode_difference = np.abs(hybrid_image - full_image)
        hybrid_mask, full_mask = visibility(hybrid_tsv), visibility(full_tsv)
        mode_results["full_ray_vs_hybrid"] = {
            "visibility_mismatches": sum(hybrid_mask.get(key) != value for key, value in full_mask.items())
            + sum(key not in full_mask for key in hybrid_mask),
            "pfm_max_abs": float(mode_difference.max(initial=0.0)),
            "pfm_mean_abs": float(mode_difference.mean()),
        }
        mode_results["paired_samples"] = raw_samples
        report["sizes"][tag] = mode_results
        print(json.dumps({tag: mode_results}, indent=2))

    report_path = output_dir / "benchmark-summary.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"summary={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
