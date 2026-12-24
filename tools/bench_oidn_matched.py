"""Held-out direct-emission OIDN versus raw higher-spp quality and cost."""
from pathlib import Path
import argparse
import json
import os
import random
import statistics
import subprocess
import time

import numpy as np
from bench_oidn import OIDN, SIZE, THREADS, prepare, references, quality
from reference import read_pfm

LOW_SPP = (4, 16, 64)
RAW_SPP = (4, 16, 64, 256, 512, 1024)
DENOISE_SEEDS = (1701, 1719, 1733, 1751)
RAW_SEEDS = (2701, 2719, 2733, 2751)
RENDER_WORKERS = 14


def command_time(args, **kwargs):
    start = time.perf_counter()
    result = subprocess.run(args, check=True, **kwargs)
    return result, (time.perf_counter() - start) * 1000


def run(name):
    scene, ref_folder = prepare(name)
    a, b = references(scene, ref_folder)
    ref = (a + b) * .5
    gradient = np.zeros(ref.shape[:2])
    gradient[1:] += np.sum((ref[1:] - ref[:-1])**2, axis=2)
    gradient[:, 1:] += np.sum((ref[:, 1:] - ref[:, :-1])**2, axis=2)
    edge = gradient >= np.quantile(gradient, .9)
    folder = Path("out/oidn/matched") / name
    folder.mkdir(parents=True, exist_ok=True)
    albedo, normal = folder / "albedo.raw", folder / "normal.raw"
    guides = os.environ.get("OIDN_GUIDES_EXE", "build/oidn_guides.exe")
    dims, guide_ms = command_time([guides, str(scene), str(albedo), str(normal)],
                                  stdout=subprocess.PIPE, text=True)
    assert list(map(int, dims.stdout.split())) == [SIZE, SIZE]
    for path in (albedo, normal):
        values = np.fromfile(path, "<f4")
        assert values.size == SIZE*SIZE*3 and np.isfinite(values).all()
    renderer = os.environ.get("OIDN_RENDER_EXE", "build/rt_render.exe")
    emission_exe = os.environ.get("OIDN_EMISSION_EXE", "build/oidn_emission.exe")
    probe = os.environ.get("OIDN_PROBE_EXE", "out/oidn_probe.exe")
    env = os.environ.copy()
    env["PATH"] = str(OIDN.resolve()) + os.pathsep + env.get("PATH", "")
    env["OIDN_NUM_THREADS"] = str(THREADS)
    env["OIDN_SET_AFFINITY"] = "0"
    rows = []

    def save_progress():
        (folder / "results.json").write_text(json.dumps(dict(scene=name, guide_process_ms=guide_ms,
            reference_floor=float(np.mean((a-b)**2)/4), rows=rows), indent=1)+"\n", encoding="utf-8")

    def render(spp, seed, kind):
        image = folder / f"{kind}-{spp}-{seed}.pfm"
        args = [renderer, str(scene), str(image), str(spp), str(seed), "6",
                "--camera-sobol", "--path-sobol", "--light-sampling", "power",
                "--sah", "--avx2", "--compact8", "--near-auto", "--workers", str(RENDER_WORKERS)]
        _, wall = command_time(args, stdout=subprocess.DEVNULL)
        meta = json.loads(Path(str(image) + ".json").read_text())
        return read_pfm(image).astype(float), meta["render_ms"], wall

    for spp in RAW_SPP:
        for seed in RAW_SEEDS:
            if spp <= 256:
                raw, render_ms, wall_ms = render(spp, seed, "raw")
            else:
                # The path Sobol implementation supports at most 256 spp.
                # Average independent 256-spp batches to retain the same sampler.
                batches = [render(256, seed*10+i, f"raw-{spp}-batch") for i in range(spp//256)]
                raw = np.mean([b[0] for b in batches], axis=0)
                render_ms = sum(b[1] for b in batches)
                wall_ms = sum(b[2] for b in batches)
            rows.append(dict(method="raw", spp=spp, seed=seed, render_ms=render_ms,
                             render_process_ms=wall_ms, quality=quality(raw, a, b, edge)))
        save_progress()
        print(name, "raw", spp, flush=True)

    for spp in LOW_SPP:
        for seed in DENOISE_SEEDS:
            raw, render_ms, wall_ms = render(spp, seed, "denoise")
            emission_file = folder / "emission.raw"
            _, emission_ms = command_time([emission_exe, str(scene), str(spp), str(seed),
                                           str(emission_file)], stdout=subprocess.DEVNULL)
            emission = np.fromfile(emission_file, "<f4").reshape(raw.shape).astype(float)
            min_residual = float(np.min(raw - emission))
            if min_residual < -1e-5:
                raise AssertionError((name, spp, seed, min_residual))
            inp, out = folder / "residual.raw", folder / "denoised.raw"
            np.maximum(raw - emission, 0).astype("<f4").tofile(inp)
            modes = [False, True]
            random.Random(seed+spp).shuffle(modes)
            for guided in modes:
                args = [probe, str(inp), str(out), str(SIZE), str(SIZE), str(THREADS), "3"]
                if guided:
                    args += [str(albedo), str(normal), "1"]
                proc, oidn_wall = command_time(args, env=env, stdout=subprocess.PIPE, text=True)
                timing = json.loads(proc.stdout)
                den = np.fromfile(out, "<f4").reshape(raw.shape).astype(float) + emission
                if not np.isfinite(den).all():
                    raise AssertionError((name, spp, seed, guided, "nonfinite"))
                rows.append(dict(method="guided" if guided else "color", spp=spp, seed=seed,
                                 render_ms=render_ms, render_process_ms=wall_ms,
                                 emission_process_ms=emission_ms, guide_process_ms=guide_ms if guided else 0,
                                 oidn_process_ms=oidn_wall, oidn=timing, min_residual=min_residual,
                                 quality=quality(den, a, b, edge)))
        print(name, "OIDN", spp, flush=True)
        save_progress()

    summaries = []
    for method in ("color", "guided"):
        for spp in LOW_SPP:
            group = [r for r in rows if r["method"] == method and r["spp"] == spp]
            mean_error = statistics.mean(r["quality"]["corrected_mse"] for r in group)
            candidates = []
            for raw_spp in RAW_SPP:
                raw = [r for r in rows if r["method"] == "raw" and r["spp"] == raw_spp]
                if statistics.mean(r["quality"]["corrected_mse"] for r in raw) <= mean_error:
                    candidates.append((raw_spp, raw))
            match = candidates[0] if candidates else None
            warm = [r["render_ms"] + r["emission_process_ms"] + statistics.median(r["oidn"]["resident_ms"])
                    for r in group]
            cold = [r["render_process_ms"] + r["emission_process_ms"] + r["oidn_process_ms"]
                    for r in group]
            summary = dict(method=method, spp=spp, mean_corrected_mse=mean_error,
                           static_guide_ms=guide_ms if method == "guided" else 0,
                           warm_render_emission_oidn_ms=statistics.median(warm),
                           cold_process_sum_ms=statistics.median(cold),
                           matched_raw_spp=match[0] if match else None)
            if match:
                raw_ms = statistics.median(r["render_ms"] for r in match[1])
                summary.update(matched_raw_render_ms=raw_ms,
                               raw_over_warm=raw_ms/statistics.median(warm),
                               raw_over_warm_with_guide=raw_ms/(statistics.median(warm)+summary["static_guide_ms"]))
            summaries.append(summary)
            print(name, method, spp, "MSE", round(mean_error, 7), "raw match",
                  summary["matched_raw_spp"], "warm ms", round(statistics.median(warm), 2), flush=True)
    (folder / "results.json").write_text(json.dumps(dict(scene=name, render_workers=RENDER_WORKERS,
        guide_process_ms=guide_ms,
        reference_floor=float(np.mean((a-b)**2)/4), rows=rows, summaries=summaries), indent=1)+"\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=("cornell", "many_lights", "rough"))
    args = parser.parse_args()
    for name in ((args.scene,) if args.scene else ("cornell", "many_lights", "rough")):
        run(name)
