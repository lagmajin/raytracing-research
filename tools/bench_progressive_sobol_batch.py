#!/usr/bin/env python3
"""Measure renderer-process batching for progressive shared-Sobol camera samples."""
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


def run(exe, scene, out_dir, passes, seed, depth, chunk_size):
    command = [sys.executable, str(ROOT / "tools" / "progressive.py"), str(scene),
               "--exe", str(exe), "--output-dir", str(out_dir), "--batches", str(passes),
               "--spp", "1", "--seed", str(seed), "--depth", str(depth)]
    if chunk_size == 1:
        command += ["--camera-sampler", "shared-sobol"]
    else:
        command += ["--camera-sampler", "shared-sobol-batch", "--chunk-size", str(chunk_size)]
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
    render_ms = sum(json.loads((out_dir / entry["part"]).with_suffix(".pfm.json")
                               .read_text(encoding="utf-8"))["render_ms"] for entry in manifest["completed"])
    build_ms = sum(json.loads((out_dir / entry["part"]).with_suffix(".pfm.json")
                              .read_text(encoding="utf-8"))["build_ms"] for entry in manifest["completed"])
    return read_pfm(out_dir / "preview.pfm"), {
        "process_ms": elapsed_ms,
        "renderer_build_ms_sum": build_ms,
        "renderer_ms_sum": render_ms,
        "renderer_processes": len(manifest["completed"]),
        "peak_wset_bytes": peak_wset,
    }


def scene_size(source, path, width, height):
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
    with tempfile.TemporaryDirectory(prefix="progressive-sobol-batch-") as temp:
        root = pathlib.Path(temp)
        source = ROOT / "scenes" / "cornell.rt"
        scene64 = source
        scene512 = root / "cornell-512x384.rt"
        scene_size(source, scene512, 512, 384)
        cases = (("cornell-64x64", scene64), ("cornell-512x384", scene512))
        chunk_modes = tuple(dict.fromkeys((1, 4, args.passes)))
        try:
            renderer_label = str(exe.relative_to(ROOT))
        except ValueError:
            renderer_label = exe.name
        report = {"version": 1, "renderer": renderer_label,
                  "renderer_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
                  "platform": platform.platform(), "passes": args.passes, "spp_per_pass": 1,
                  "base_seed": args.seed, "depth": args.depth, "repeats": args.repeats,
                  "sequence": "shared 2D Sobol, global index=batch, key=base seed; path seed=base+index",
                  "chunk_sizes": list(chunk_modes), "cases": []}
        cases_result = []
        for case_name, scene in cases:
            timings = {mode: [] for mode in chunk_modes}
            images = {mode: None for mode in chunk_modes}
            peak = {mode: 0 for mode in chunk_modes}
            build_sums = {mode: [] for mode in chunk_modes}
            render_sums = {mode: [] for mode in chunk_modes}
            for repeat in range(args.repeats):
                order = list(chunk_modes)
                shift = repeat % len(order)
                order = order[shift:] + order[:shift]
                for mode in order:
                    out_dir = root / f"{case_name}-chunk-{mode}-repeat-{repeat}"
                    image, info = run(exe, scene, out_dir, args.passes, args.seed, args.depth, mode)
                    if images[mode] is None:
                        images[mode] = image
                    else:
                        np.testing.assert_array_equal(images[mode], image,
                                                      err_msg=f"{case_name}: chunk {mode} changed between repeats")
                    timings[mode].append(info["process_ms"])
                    build_sums[mode].append(info["renderer_build_ms_sum"])
                    render_sums[mode].append(info["renderer_ms_sum"])
                    peak[mode] = max(peak[mode], info["peak_wset_bytes"])
            reference = images[1]
            modes = []
            for mode in chunk_modes:
                error = images[mode] - reference
                modes.append({"chunk_size": mode,
                              "median_process_ms": float(statistics.median(timings[mode])),
                              "median_build_ms_sum": float(statistics.median(build_sums[mode])),
                              "median_render_ms_sum": float(statistics.median(render_sums[mode])),
                              "peak_renderer_wset_bytes": peak[mode],
                              "max_abs_vs_1spp": float(np.max(np.abs(error))),
                              "mean_abs_vs_1spp": float(np.mean(np.abs(error))),
                              "renderer_processes": (args.passes + mode - 1) // mode})
            cases_result.append({"name": case_name, "size": list(images[1].shape[:2][::-1]), "modes": modes})
        report["cases"] = cases_result
        data = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(data, encoding="utf-8")
        else:
            print(data)


if __name__ == "__main__":
    raise SystemExit(main())
