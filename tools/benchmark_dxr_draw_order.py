#!/usr/bin/env python3
"""Compare front-to-back and back-to-front raster order in the DXR hybrid probe."""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm  # noqa: E402


def run(command: list[str]) -> str:
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    output = result.stdout + result.stderr
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}\n{output}")
    return output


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
    parser.add_argument("--scene", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=7)
    args = parser.parse_args()
    if args.iterations < 3:
        parser.error("--iterations must be at least 3")
    for name in ("exe", "vertex", "fragment", "compute", "scene"):
        setattr(args, name, getattr(args, name).resolve())
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    modes = ("front-to-back", "back-to-front")
    times: dict[str, list[float]] = {mode: [] for mode in modes}
    final_outputs: dict[str, tuple[Path, Path]] = {}
    adapter: str | None = None

    def invoke(mode: str, label: str) -> None:
        nonlocal adapter
        prefix = output_dir / f"{label}-{mode}"
        output = run([
            str(args.exe), str(args.scene), str(args.vertex), str(args.fragment), str(args.compute),
            "--draw-order", mode, "--output-prefix", str(prefix),
        ])
        timing: float | None = None
        for line in output.splitlines():
            if line.startswith("adapter=") and adapter is None:
                adapter = line.split(" size=", 1)[0].removeprefix("adapter=")
            if "gpu_primary_shadow_ms=" not in line:
                continue
            fields = dict(item.split("=", 1) for item in line.split() if "=" in item)
            timing = float(fields["gpu_primary_shadow_ms"])
            errors = ("id_mismatches", "material_mismatches", "distance_over_3e-5",
                      "position_over_3e-5", "normal_over_3e-5", "visibility_mismatches", "color_over_5e-5")
            if any(int(fields[key]) != 0 for key in errors):
                raise RuntimeError(f"correctness mismatch; refusing to count as a successful sample:\n{output}")
        if timing is None:
            raise RuntimeError(f"GPU timestamp missing:\n{output}")
        if label != "warmup":
            times[mode].append(timing)
            final_outputs[mode] = (Path(str(prefix) + ".pfm"), Path(str(prefix) + ".visibility.tsv"))

    for mode in modes:
        invoke(mode, "warmup")
    for pair in range(args.iterations):
        order = modes if pair % 2 == 0 else tuple(reversed(modes))
        for mode in order:
            invoke(mode, f"pair-{pair + 1}")

    front_pfm, front_tsv = final_outputs["front-to-back"]
    back_pfm, back_tsv = final_outputs["back-to-front"]
    if not times["front-to-back"] or not times["back-to-front"]:
        raise RuntimeError("no successful timing samples")
    difference = np.abs(read_pfm(str(front_pfm)) - read_pfm(str(back_pfm)))
    front_mask, back_mask = visibility(front_tsv), visibility(back_tsv)
    mask_mismatches = sum(front_mask.get(key) != value for key, value in back_mask.items())
    mask_mismatches += sum(key not in back_mask for key in front_mask)
    ratios = [back / front for front, back in zip(times["front-to-back"], times["back-to-front"])]
    report = {
        "device_timing": "D3D12 timestamp query; AS/PSO setup, readback, and output files excluded",
        "processes": "one process per sample; AS input/IDs remain in scene order while only raster vertices are sorted",
        "order": "one warm-up per mode, then alternating front-to-back/back-to-front process order",
        "iterations": args.iterations,
        "adapter": adapter,
        "front_to_back_gpu_ms": times["front-to-back"],
        "back_to_front_gpu_ms": times["back-to-front"],
        "front_to_back_summary": summary(times["front-to-back"]),
        "back_to_front_summary": summary(times["back-to-front"]),
        "paired_back_over_front_samples": ratios,
        "paired_back_over_front_median": statistics.median(ratios),
        "visibility_rows": len(front_mask),
        "visibility_mismatches": mask_mismatches,
        "pfm_max_abs": float(difference.max(initial=0.0)),
        "pfm_mean_abs": float(difference.mean()),
    }
    print(json.dumps(report, indent=2))
    report_path = output_dir / "benchmark-draw-order.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"summary={report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
