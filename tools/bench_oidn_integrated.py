"""Compare separate and integrated emission AOVs through CPU OIDN end to end."""
import argparse
import json
import os
import re
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]
OIDN = ROOT / "out/oidn251/oidn-2.5.1.x64.windows/bin"


def timed(cmd, **kwargs):
    start = time.perf_counter()
    proc = subprocess.run([str(x) for x in cmd], check=True, **kwargs)
    return proc, (time.perf_counter() - start) * 1000


def pipeline(scene, folder, spp, seed, integrated, args, env):
    folder.mkdir(parents=True, exist_ok=True)
    image, emission = folder / "beauty.pfm", folder / "emission.raw"
    residual, filtered = folder / "residual.raw", folder / "filtered.raw"
    start = time.perf_counter()
    cmd = [args.renderer, scene, image, spp, seed, 6, "--camera-sobol", "--path-sobol",
           "--light-sampling", "power", "--sah", "--avx2", "--compact8", "--near-auto"]
    if integrated:
        cmd += ["--emission-aov", emission]
    _, render_ms = timed(cmd, stdout=subprocess.DEVNULL)
    emission_ms = 0
    if not integrated:
        _, emission_ms = timed([args.emission, scene, spp, seed, emission], stdout=subprocess.DEVNULL)
    raw = read_pfm(image).astype(np.float32)
    h, w, _ = raw.shape
    emit = np.fromfile(emission, dtype="<f4").reshape(raw.shape)
    if np.min(raw - emit) < -1e-5:
        raise AssertionError("emission exceeds beauty")
    np.maximum(raw - emit, 0).astype("<f4").tofile(residual)
    io_ms = (time.perf_counter() - start) * 1000 - render_ms - emission_ms
    proc, oidn_ms = timed([args.probe, residual, filtered, w, h, args.threads, 1],
                          env=env, stdout=subprocess.PIPE, text=True)
    output = np.fromfile(filtered, dtype="<f4").reshape(raw.shape) + emit
    total_ms = (time.perf_counter() - start) * 1000
    if not np.isfinite(output).all():
        raise AssertionError("nonfinite output")
    return output, emit, raw, dict(total_ms=total_ms, render_process_ms=render_ms,
        emission_process_ms=emission_ms, input_io_ms=io_ms, oidn_process_ms=oidn_ms,
        oidn=json.loads(proc.stdout))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--renderer", type=Path, default=ROOT / "build-x64/rt_render.exe")
    p.add_argument("--emission", type=Path, default=ROOT / "build-x64/oidn_emission.exe")
    p.add_argument("--probe", type=Path, default=ROOT / "out/oidn_probe.exe")
    p.add_argument("--oidn-bin", type=Path, default=OIDN)
    p.add_argument("--threads", type=int, default=14)
    p.add_argument("--size", type=int, default=128)
    p.add_argument("--scenes", nargs="+", choices=["cornell", "many_lights", "rough"],
                   default=["cornell", "many_lights", "rough"])
    p.add_argument("--spp", nargs="+", type=int, default=[16, 64])
    p.add_argument("--seeds", nargs="+", type=int, default=[1701, 1719, 1733])
    p.add_argument("--output", type=Path, default=ROOT / "out/oidn-integrated")
    args = p.parse_args()
    for key in ("renderer", "emission", "probe", "oidn_bin", "output"):
        setattr(args, key, getattr(args, key).resolve())
    env = os.environ.copy()
    env["PATH"] = str(args.oidn_bin) + os.pathsep + env.get("PATH", "")
    env["OIDN_NUM_THREADS"] = str(args.threads)
    env["OIDN_SET_AFFINITY"] = "0"
    args.output.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in args.scenes:
        folder = args.output / name
        folder.mkdir(exist_ok=True)
        source = (ROOT / "scenes" / (name + ".rt")).read_text(encoding="utf-8-sig")
        source = re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {args.size} {args.size}", source, count=1)
        if name == "rough":
            source = source.replace("ggxauto ", "ggx ")
        scene = folder / "scene.rt"
        scene.write_text(source, encoding="utf-8")
        for spp in args.spp:
            for seed in args.seeds:
                order = [False, True] if len(rows) % 2 == 0 else [True, False]
                results = {}
                for integrated in order:
                    results[integrated] = pipeline(scene, folder / ("integrated" if integrated else "separate"),
                                                   spp, seed, integrated, args, env)
                a, b = results[False], results[True]
                diffs = [float(np.max(np.abs(a[i] - b[i]))) for i in range(3)]
                if max(diffs) > 1e-5:
                    raise AssertionError((name, spp, seed, "output mismatch", diffs))
                row = dict(scene=name, spp=spp, seed=seed, order=["integrated" if x else "separate" for x in order],
                           max_output_diff=diffs[0], max_emission_diff=diffs[1], max_beauty_diff=diffs[2],
                           separate=a[3], integrated=b[3])
                rows.append(row)
                (args.output / "results.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
                print(name, spp, seed, round(a[3]["total_ms"], 1), round(b[3]["total_ms"], 1),
                      "max diff", max(diffs), flush=True)
    for name in args.scenes:
        for spp in args.spp:
            group = [r for r in rows if r["scene"] == name and r["spp"] == spp]
            print(name, spp, "median separate/integrated ms",
                  *(round(statistics.median(r[m]["total_ms"] for r in group), 1)
                    for m in ("separate", "integrated")), "median paired speedup",
                  round(statistics.median(r["separate"]["total_ms"] / r["integrated"]["total_ms"]
                                          for r in group), 3), flush=True)


if __name__ == "__main__":
    main()
