"""Interleaved GPU timestamp trials for the fixed alpha cutout probe."""
import argparse
import json
import math
import random
import statistics
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_omm_probe.exe")
    parser.add_argument("--trials", type=int, default=11)
    parser.add_argument("--level", type=int, choices=range(6), default=1)
    parser.add_argument("--tiles", type=int, choices=range(1, 17), default=1)
    parser.add_argument("--wrap", action="store_true")
    parser.add_argument("--uv-scale", type=int, choices=range(1, 17), default=2)
    parser.add_argument("--alpha-pattern", choices=("mixed", "checker", "threshold", "opaque", "transparent"), default="mixed")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 3:
        parser.error("at least three trials required")
    modes = ["texture-no-omm", "texture-baseline", "texture", "texture-anyhit"]
    rows = {mode: [] for mode in modes}
    builds = {mode: [] for mode in modes}
    candidates = {mode: [] for mode in modes}
    components = {mode: dict(omm_ms=[], blas_ms=[]) for mode in modes}
    rng = random.Random(2741)
    for _ in range(args.trials):
        order = modes.copy()
        rng.shuffle(order)
        for mode in order:
            output = subprocess.check_output([args.exe, "--" + mode, "--level", str(args.level),
                "--tiles", str(args.tiles), "--alpha-pattern", args.alpha_pattern,
                "--uv-scale", str(args.uv_scale),
                "--bench", *(["--wrap"] if args.wrap else [])], text=True)
            fields = dict(item.split("=", 1) for item in output.strip().split())
            if fields.get("verify") != "ok":
                raise RuntimeError(output)
            rows[mode].append(float(fields["gpu_ms"]))
            builds[mode].append(float(fields["omm_build_ms"]) + float(fields["blas_build_ms"]))
            candidates[mode].append(int(fields["candidates"]))
            components[mode]["omm_ms"].append(float(fields["omm_build_ms"]))
            components[mode]["blas_ms"].append(float(fields["blas_build_ms"]))
    summary = {}
    for mode, values in rows.items():
        ordered = sorted(values)
        summary[mode] = dict(median_ms=statistics.median(values),
                             min_ms=ordered[0], max_ms=ordered[-1],
                             candidates_per_validation_rays=int(statistics.median(candidates[mode])),
                             build_median_ms=statistics.median(builds[mode]),
                             omm_median_ms=statistics.median(components[mode]["omm_ms"]),
                             blas_median_ms=statistics.median(components[mode]["blas_ms"]))
    saved = summary["texture-no-omm"]["median_ms"] - summary["texture"]["median_ms"]
    extra = summary["texture"]["build_median_ms"] - summary["texture-no-omm"]["build_median_ms"]
    crossover = max(0, math.ceil(extra / saved)) if saved > 0 else None
    anyhit_saved = summary["texture-anyhit"]["median_ms"] - summary["texture"]["median_ms"]
    anyhit_extra = summary["texture"]["build_median_ms"] - summary["texture-anyhit"]["build_median_ms"]
    anyhit_crossover = max(0, math.ceil(anyhit_extra / anyhit_saved)) if anyhit_saved > 0 else None
    paired_anyhit = [a - b for a, b in zip(rows["texture-anyhit"], rows["texture"])]
    bootstrap_rng = random.Random(941)
    bootstrap_means = sorted(statistics.mean(bootstrap_rng.choices(paired_anyhit, k=len(paired_anyhit)))
                             for _ in range(20000))
    bootstrap95 = [bootstrap_means[int(.025 * (len(bootstrap_means) - 1))],
                   bootstrap_means[int(.975 * (len(bootstrap_means) - 1))]]
    args.output.write_text(json.dumps(dict(level=args.level, wrap=args.wrap, uv_scale=args.uv_scale, alpha_pattern=args.alpha_pattern, triangles=args.tiles**2, rays_per_dispatch=65536, repeats=64,
        trials=args.trials, summary=summary, gpu_ms=rows, build_ms=builds, build_components=components,
        candidate_counts=candidates, estimated_break_even_dispatches=crossover,
        estimated_break_even_dispatches_vs_anyhit=anyhit_crossover,
        paired_anyhit_minus_omm_gpu_ms=dict(mean=statistics.mean(paired_anyhit),
            median=statistics.median(paired_anyhit),bootstrap95_mean=bootstrap95)), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
