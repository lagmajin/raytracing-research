#!/usr/bin/env python3
"""Compare the D3D12 raster-hybrid probe with its all-primary-DXR control."""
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
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n{output}")
    return output


def scene_at_size(source: Path, target: Path, width: int, height: int) -> None:
    lines = source.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("size "):
            lines[index] = f"size {width} {height}"
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
    raise RuntimeError(f"scene has no size directive: {source}")


def visibility(path: Path) -> dict[tuple[int, ...], int]:
    result: dict[tuple[int, ...], int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0].isdigit():
            result[(int(fields[0]), int(fields[1]))] = int(fields[2])
        elif len(fields) == 7 and fields[0].isdigit():
            key = (int(fields[0]), int(fields[1]), int(fields[2]))
            if key in result:
                raise RuntimeError(f"duplicate per-light visibility row {key} in {path}")
            result[key] = int(fields[3])
    return result


def summary(values: list[float]) -> dict[str, float | int]:
    return {
        "samples": len(values),
        "median_ms": statistics.median(values),
        "mean_ms": statistics.fmean(values),
        "min_ms": min(values),
        "max_ms": max(values),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--vertex", type=Path, required=True)
    parser.add_argument("--fragment", type=Path, required=True)
    parser.add_argument("--compute", type=Path, required=True)
    parser.add_argument("--scene", type=Path, default=ROOT / "scenes/triangles.rt")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=7)
    parser.add_argument("--sizes", nargs="+", choices=("64x64", "512x384"), default=("64x64", "512x384"))
    args = parser.parse_args()
    if args.iterations < 3:
        parser.error("--iterations must be at least 3")
    for name in ("exe", "vertex", "fragment", "compute", "scene"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "device_timing": "D3D12 timestamp query; AS build, PSO setup, host readback, and file output excluded",
        "order": "one warm-up per mode, then alternating raster-hybrid/full-primary process order",
        "iterations_per_mode": args.iterations,
        "adapter": None,
        "sizes": {},
    }

    for tag in args.sizes:
        width, height = (int(value) for value in tag.split("x"))
        scene_path = output_dir / f"triangles-{tag}.rt"
        scene_at_size(args.scene, scene_path, width, height)
        times: dict[str, list[float]] = {"raster-hybrid": [], "full-primary": []}
        adapter_name: str | None = None
        final_outputs: dict[str, tuple[Path, Path]] = {}

        def invoke(mode: str, label: str, keep_outputs: bool) -> None:
            nonlocal adapter_name
            prefix = output_dir / f"{tag}-{label}-{mode}"
            command = [str(args.exe), str(scene_path), str(args.vertex), str(args.fragment), str(args.compute)]
            if mode == "full-primary":
                command.append("--full-primary")
            command.extend(("--output-prefix", str(prefix)))
            output = run(command)
            timing: float | None = None
            for line in output.splitlines():
                if line.startswith("adapter=") and adapter_name is None:
                    adapter_name = line.split(" size=", 1)[0].removeprefix("adapter=")
                if "gpu_primary_shadow_ms=" in line:
                    fields = dict(item.split("=", 1) for item in line.split() if "=" in item)
                    timing = float(fields["gpu_primary_shadow_ms"])
                    if int(fields["visibility_mismatches"]) != 0 or int(fields["color_over_5e-5"]) != 0:
                        raise RuntimeError(f"parity threshold failed:\n{output}")
            if timing is None:
                raise RuntimeError(f"GPU timestamp missing:\n{output}")
            if label != "warmup":
                times[mode].append(timing)
                if keep_outputs:
                    final_outputs[mode] = (Path(str(prefix) + ".pfm"), Path(str(prefix) + ".visibility.tsv"))

        invoke("raster-hybrid", "warmup", False)
        invoke("full-primary", "warmup", False)
        for iteration in range(args.iterations):
            order = ("raster-hybrid", "full-primary") if iteration % 2 == 0 else ("full-primary", "raster-hybrid")
            for mode in order:
                invoke(mode, f"sample-{iteration + 1}", keep_outputs=True)

        hybrid_pfm, hybrid_tsv = final_outputs["raster-hybrid"]
        full_pfm, full_tsv = final_outputs["full-primary"]
        hybrid_image, full_image = read_pfm(str(hybrid_pfm)), read_pfm(str(full_pfm))
        image_difference = np.abs(hybrid_image - full_image)
        hybrid_mask, full_mask = visibility(hybrid_tsv), visibility(full_tsv)
        if not hybrid_mask or not full_mask:
            raise RuntimeError("visibility output is empty; refusing to count parity as success")
        mask_mismatches = sum(hybrid_mask.get(key) != value for key, value in full_mask.items())
        mask_mismatches += sum(key not in full_mask for key in hybrid_mask)
        paired_ratios = [full / hybrid for hybrid, full in zip(times["raster-hybrid"], times["full-primary"])]
        result = {
            "raster_hybrid": summary(times["raster-hybrid"]),
            "full_primary": summary(times["full-primary"]),
            "raster_hybrid_gpu_ms_samples": times["raster-hybrid"],
            "full_primary_gpu_ms_samples": times["full-primary"],
            "paired_full_over_hybrid_samples": paired_ratios,
            "paired_full_over_hybrid_median": statistics.median(paired_ratios),
            "visibility_rows": len(hybrid_mask),
            "visibility_mismatches": mask_mismatches,
            "pfm_max_abs": float(image_difference.max(initial=0.0)),
            "pfm_mean_abs": float(image_difference.mean()),
        }
        report["adapter"] = adapter_name
        report["sizes"][tag] = result
        print(json.dumps({tag: result}, indent=2))

    report_path = output_dir / "benchmark-summary.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"summary={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
