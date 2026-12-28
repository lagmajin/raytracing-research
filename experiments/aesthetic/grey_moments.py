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
    args = parser.parse_args()
    vk = args.api == "vk"
    out = args.out
    out.mkdir(exist_ok=False, parents=True)
    shaders = args.build/"nri-shaders"
    executable = args.build/"Release"/("rt_nri_vk_gbuffer_probe.exe" if vk else "rt_dxr.exe")
    frames = 16 if vk else 32
    pixels = 1920*1080
    results = {key: [] for key in ("host", "fixed", "adaptive")}

    def run(key):
        ref = key == "reference"
        target = out/(key+".pfm")
        n = (64 if vk else 256) if ref else frames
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
        if key == "adaptive":
            cmd += ["--adaptive-error", str(args.error)]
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
        if not 0 < count <= pixels*n or (key != "adaptive" and count != pixels*n):
            raise ValueError("unexpected evaluated pass count")
        entry = dict(mode=key, ms=ms, passes=count/pixels, bytes=size,
                     command=list(map(str,cmd)), stdout=proc.stdout)
        with (out/"runs.jsonl").open("a") as log:
            print(json.dumps(entry), file=log)
        if not ref:
            results[key].append(ms)
        print(key, round(ms, 2), round(count/pixels, 3), flush=True)

    run("reference")
    keys = list(results)
    for i in range(len(keys)):
        for key in keys[i:]+keys[:i]:
            run(key)
    print("median ms", {k: round(median(times), 2) for k, times in results.items()})
    rgb = {key: read_pfm(out/(key+".pfm")) for key in [*keys, "reference"]}
    if not all(x.shape == (1080,1920,3) and np.isfinite(x).all() for x in rgb.values()):
        raise ValueError("invalid HDR output")
    np.testing.assert_allclose(rgb["host"], rgb["fixed"], rtol=2e-5, atol=1e-6)
    screen = {key: display(value, 3.0, "aces") for key,value in rgb.items()}
    for key in ("fixed", "adaptive", "reference"):
        delta = screen[key].astype(float)-screen["reference"]
        print(key, "linear RMSE", np.mean((rgb[key]-rgb["reference"])**2)**0.5,
              "display MAE", np.abs(delta).mean(), "display RMSE", np.mean(delta**2)**0.5)
        Image.fromarray(screen[key]).save(out/(key+".png"))
    crops = [np.hstack([screen[key][y:y+320,x:x+512] for key in ("fixed","adaptive","reference")])
             for x,y in [(1300,490),(680,735)]]
    Image.fromarray(np.vstack(crops)).save(out/"crops.png")
    Image.fromarray(np.hstack([screen["fixed"],screen["adaptive"]])).save(out/"pair.png")


if __name__ == "__main__":
    main()
