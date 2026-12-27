#!/usr/bin/env python3
"""Compare independent, BVH-range, and per-pass raster-range CPU Sobol rendering."""
import argparse
import hashlib
import json
import pathlib
import platform
import statistics
import subprocess
import sys
import tempfile
import time

import numpy as np
import psutil

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def run(exe, scene, out_dir, passes, seed, depth, sampler, chunk_size=1):
    command = [sys.executable, str(ROOT / "tools" / "progressive.py"), str(scene),
               "--exe", str(exe), "--output-dir", str(out_dir), "--batches", str(passes),
               "--spp", "1", "--seed", str(seed), "--depth", str(depth),
               "--camera-sampler", sampler]
    if sampler in ("shared-sobol-batch", "shared-sobol-raster-batch"):
        command += ["--chunk-size", str(chunk_size)]
    start = time.perf_counter()
    peak_wset = 0
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, text=True)
        parent = psutil.Process(process.pid)
        while process.poll() is None:
            try:
                for child in parent.children(recursive=True):
                    try:
                        peak_wset = max(peak_wset, child.memory_info().peak_wset)
                    except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
                        pass
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            time.sleep(0.01)
        process.wait()
        log.seek(0)
        output = log.read()
    elapsed_ms = (time.perf_counter() - start) * 1000
    if process.returncode:
        raise RuntimeError(f"command failed: {' '.join(map(str, command))}\n{output}")
    manifest = json.loads((out_dir / ".progressive.json").read_text(encoding="utf-8"))
    sidecars = [json.loads((out_dir / (entry["part"] + ".json")).read_text(encoding="utf-8"))
                for entry in manifest["completed"]]
    raster_setup = sum(item["cpu_primary_raster_setup_ms"] for item in sidecars)
    return read_pfm(out_dir / "preview.pfm"), {
        "process_ms": elapsed_ms,
        "renderer_build_ms_sum": sum(item["build_ms"] for item in sidecars),
        "renderer_ms_sum": sum(item["render_ms"] for item in sidecars),
        "raster_setup_ms_sum": raster_setup,
        "peak_wset_bytes": peak_wset,
        "candidate_buffer_peak_bytes": max(item["cpu_primary_buffer_bytes"] for item in sidecars),
        "candidate_scratch_peak_bytes": max(item["cpu_primary_peak_scratch_bytes"] for item in sidecars),
        "raster_used_all_passes": all(item["cpu_primary_raster_used"] for item in sidecars),
        "renderer_processes": len(sidecars),
    }


def resize_scene(source, path, width, height):
    lines = source.read_text(encoding="ascii").splitlines()
    for index, line in enumerate(lines):
        if line.strip().startswith("size "):
            lines[index] = f"size {width} {height}"
            path.write_text("\n".join(lines) + "\n", encoding="ascii")
            return
    raise RuntimeError(f"scene has no size directive: {source}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_render", type=pathlib.Path)
    parser.add_argument("--passes", type=int, default=16)
    parser.add_argument("--seed", type=int, default=5100)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()
    if args.passes < 2 or args.passes > 8388608 or args.repeats < 2 or args.seed < 0:
        parser.error("passes must be 2..2^23, repeats >= 2, and seed non-negative")
    exe = args.rt_render.resolve()
    if not exe.is_file():
        parser.error(f"renderer does not exist: {exe}")
    with tempfile.TemporaryDirectory(prefix="progressive-sobol-raster-batch-") as temp:
        root = pathlib.Path(temp)
        source = ROOT / "scenes" / "triangles.rt"
        scene64 = source
        scene512 = root / "triangles-512x384.rt"
        resize_scene(source, scene512, 512, 384)
        cases = (("triangles-64x64", scene64), ("triangles-512x384", scene512))
        samplers = (("independent-1spp", "shared-sobol", 1),
                    ("single-process-bvh-range", "shared-sobol-batch", args.passes),
                    ("single-process-raster-range", "shared-sobol-raster-batch", args.passes))
        try:
            renderer_label = str(exe.relative_to(ROOT))
        except ValueError:
            renderer_label = exe.name
        report = {"version": 1, "renderer": renderer_label,
                  "renderer_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
                  "platform": platform.platform(), "passes": args.passes, "spp_per_pass": 1,
                  "base_seed": args.seed, "depth": args.depth, "repeats": args.repeats,
                  "sequence": "shared 2D Sobol, global index=batch, key=base seed; path seed=base+index",
                  "scenes": []}
        scene_reports = []
        for case_name, scene in cases:
            timing = {name: [] for name, _, _ in samplers}
            images = {name: None for name, _, _ in samplers}
            infos = {name: [] for name, _, _ in samplers}
            for repeat in range(args.repeats):
                order = list(samplers)
                shift = repeat % len(order)
                order = order[shift:] + order[:shift]
                for mode_name, sampler, chunk_size in order:
                    out_dir = root / f"{case_name}-{mode_name}-repeat-{repeat}"
                    image, info = run(exe, scene, out_dir, args.passes, args.seed, args.depth,
                                      sampler, chunk_size)
                    if sampler == "shared-sobol-raster-batch" and not info["raster_used_all_passes"]:
                        raise RuntimeError(f"{case_name}: raster mode fell back: {info}")
                    if images[mode_name] is None:
                        images[mode_name] = image
                    else:
                        np.testing.assert_array_equal(images[mode_name], image,
                                                      err_msg=f"{case_name}: {mode_name} changed between runs")
                    timing[mode_name].append(info["process_ms"])
                    infos[mode_name].append(info)
            reference = images["independent-1spp"]
            modes = []
            for mode_name, _, _ in samplers:
                error = images[mode_name] - reference
                mode_info = infos[mode_name]
                modes.append({"mode": mode_name,
                              "median_process_ms": float(statistics.median(timing[mode_name])),
                              "median_renderer_build_ms_sum": float(statistics.median(
                                  item["renderer_build_ms_sum"] for item in mode_info)),
                              "median_renderer_ms_sum": float(statistics.median(
                                  item["renderer_ms_sum"] for item in mode_info)),
                              "median_raster_setup_ms_sum": float(statistics.median(
                                  item["raster_setup_ms_sum"] for item in mode_info)),
                              "peak_wset_bytes": max(item["peak_wset_bytes"] for item in mode_info),
                              "candidate_buffer_peak_bytes": max(item["candidate_buffer_peak_bytes"]
                                                                  for item in mode_info),
                              "candidate_scratch_peak_bytes": max(item["candidate_scratch_peak_bytes"]
                                                                   for item in mode_info),
                              "max_abs_vs_independent": float(np.max(np.abs(error))),
                              "mean_abs_vs_independent": float(np.mean(np.abs(error))),
                              "renderer_processes": (args.passes if mode_name == "independent-1spp" else 1)})
            scene_reports.append({"name": case_name, "size": list(images["independent-1spp"].shape[:2][::-1]),
                                  "modes": modes})
        report["scenes"] = scene_reports
        data = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(data, encoding="utf-8")
        else:
            print(data)


if __name__ == "__main__":
    raise SystemExit(main())
