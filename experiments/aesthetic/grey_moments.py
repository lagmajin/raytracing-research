"""GPU frame averaging vs host pipeline on the measured LED room, Windows Release."""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm
from preview import display


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api", choices=("dxr", "vk"))
    parser.add_argument("build", type=Path)
    parser.add_argument("scene", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--error", default=0.08, type=float)
    parser.add_argument("--fireflies", action="store_true", help="compare previous queue, resampling, full and reduced-budget filtering")
    parser.add_argument("--queue", action="store_true", help="compare adaptive, guarded and compact dispatch")
    parser.add_argument("--guard-error", type=float, help="override tolerance only for guarded and compact modes")
    parser.add_argument("--reference", type=Path, help="reuse a matching high-sample PFM")
    args = parser.parse_args()
    vk = args.api == "vk"
    out = args.out
    out.mkdir(exist_ok=False, parents=True)
    shaders = args.build/"nri-shaders"
    executable = args.build/"Release"/("rt_nri_vk_gbuffer_probe.exe" if vk else "rt_dxr.exe")
    frames = 16 if vk else 32
    pixels = 1920*1080
    modes = ("adaptive", "guarded", "compact") if args.queue else ("host", "fixed", "adaptive")
    if args.fireflies:
        modes = ("compact", "resample", "denoise", "fast")
    results = {key: [] for key in modes}
    evaluated = {}

    def run(key):
        ref = key == "reference"
        target = out/(key+".pfm")
        n = (64 if vk else 256) if ref else frames
        if key == "fast":
            n = 11 if vk else 20
        cmd = [executable, args.scene]
        if vk:
            cmd += [shaders/"nri_gbuffer.vert.spv", shaders/"nri_gbuffer.frag.spv",
                    "--position-mode", "ray-plane", "--direct-shadow",
                    shaders/"nri_hybrid_direct_shadow.comp.spv", target, "--no-visibility",
                    "--allow-ambiguous-edges", "--area-samples", "16" if ref else "2",
                    "--resident-frames", str(n)]
        else:
            cmd += [target, "4", "1079" if ref else "42", "10", "--compact-mesh",
                    "--rr-depth", "4", "--no-stats", "--batch-passes", str(n)]
        cmd += ["--pipeline-setup", "--frame-pipeline" if key == "host" else "--gpu-mean"]
        if not vk and key != "host":
            cmd += ["--submit-passes", "4"]
        if key in ("adaptive", "guarded", "compact", "resample", "denoise", "fast"):
            tolerance = args.guard_error if key != "adaptive" and args.guard_error is not None else args.error
            cmd += ["--adaptive-error", str(tolerance)]
        if key == "guarded":
            cmd += ["--variance-guard"]
        if key in ("compact", "resample", "denoise", "fast"):
            cmd += ["--compact-active"]
        if key == "resample":
            cmd += ["--firefly-resample"]
        if key in ("denoise", "fast"):
            cmd += ["--adaptive-denoise"]
        start = time.perf_counter()
        proc = subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True)
        ms = 1000*(time.perf_counter()-start)
        count = pixels*n
        if vk:
            if key != "host":
                count = int(re.search(r"evaluated_pixel_passes=(\d+)", proc.stdout)[1])
            size = int(re.search(r"\breadback_bytes=(\d+)", proc.stdout)[1])
        else:
            meta = json.loads(target.with_suffix(".pfm.json").read_text())
            size = meta["batch_readback_bytes"]
            if key != "host":
                count = meta["evaluated_pixel_passes"]
        if size != pixels*16*(n if key == "host" else 1):
            raise ValueError("unexpected image transfer size")
        if not 0 < count <= pixels*n or (key in ("reference", "host", "fixed") and count != pixels*n):
            raise ValueError("unexpected evaluated pass count")
        gpu = float(re.search(r"workload_ms=([0-9.]+)", proc.stdout)[1]) if vk and key!="host" else (
            None if vk else meta["gpu_dispatch_ms"])
        entry = dict(gpu_ms=gpu, mode=key, ms=ms, passes=count/pixels, bytes=size,
                     command=list(map(str,cmd)), stdout=proc.stdout)
        with (out/"runs.jsonl").open("a") as log:
            print(json.dumps(entry), file=log)
        if not ref:
            results[key].append(ms)
            if args.fireflies and evaluated.setdefault(key, count) != count:
                raise ValueError(f"non-repeatable sample count for {key}")
        print(key, round(ms, 2), round(count/pixels, 3), flush=True)

    if args.reference:
        import shutil
        shutil.copyfile(args.reference, out/"reference.pfm")
    else:
        run("reference")
    keys = list(results)
    for i in range(len(keys)):
        for key in keys[i:]+keys[:i]:
            run(key)
    print("median ms", {k: round(median(times), 2) for k, times in results.items()})
    rgb = {key: read_pfm(out/(key+".pfm")) for key in [*keys, "reference"]}
    if not all(x.shape == (1080,1920,3) and np.isfinite(x).all() for x in rgb.values()):
        raise ValueError("invalid HDR output")
    if args.fireflies:
        if evaluated["denoise"] != evaluated["resample"]:
            raise ValueError("final denoise changed adaptive stopping")
        if evaluated["fast"] > evaluated["denoise"]:
            raise ValueError("shorter run evaluated more samples")
        compare = (*keys, "reference")
    elif args.queue:
        np.testing.assert_array_equal(rgb["guarded"], rgb["compact"])
        compare = ("adaptive","compact","reference")
    else:
        np.testing.assert_allclose(rgb["host"], rgb["fixed"], rtol=2e-5, atol=1e-6)
        compare = ("fixed","adaptive","reference")
    screen = {key: display(value, 3.0, "aces") for key,value in rgb.items()}
    for key in compare:
        delta = screen[key].astype(float)-screen["reference"]
        bright = np.count_nonzero(delta.mean(axis=2)>64)
        print(key, "bright residuals", bright, "linear RMSE", np.mean((rgb[key]-rgb["reference"])**2)**0.5,
              "display MAE", np.abs(delta).mean(), "display RMSE", np.mean(delta**2)**0.5)
        Image.fromarray(screen[key]).save(out/(key+".png"))
    if args.fireflies:
        compare = ("compact", "fast", "denoise", "reference")
    crops = [np.hstack([screen[key][y:y+320,x:x+512] for key in compare])
             for x,y in [(1300,490),(680,735)]]
    Image.fromarray(np.vstack(crops)).save(out/"crops.png")
    Image.fromarray(np.hstack([screen[k] for k in compare[:2]])).save(out/"pair.png")


if __name__ == "__main__":
    main()
