"""Capture or replay a deterministic renderer command and check linear transport closure."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np
from PIL import Image

from pfm import read_pfm
from preview import display

LOBES = ("diffuse", "specular", "reflection", "refraction", "sss", "coat", "visible")
PASSES = ("visible", "direct", "indirect1", "indirect2plus")


def export_exr(folder, passes=PASSES):
    import OpenEXR
    channels = {}
    for layer in ("beauty", *passes, "combined"):
        rgb = read_pfm(folder / (layer + ".pfm"), dtype=np.float32)
        for i, component in enumerate("RGB"):
            key = component if layer == "beauty" else layer + "." + component
            channels[key] = rgb[:, :, i].copy()
    OpenEXR.File({}, channels).write(str(folder / "transport.exr"))


def render(folder, command, exposure, single_pass=False, lobes=False):
    single_pass = single_pass or lobes
    passes = LOBES if lobes else PASSES
    mode = "lobes" if lobes else "all"
    if command.count("{output}") != 1:
        raise ValueError("use exactly one {output} argument for the RGB PFM")
    folder.mkdir(parents=True, exist_ok=False)
    total = None
    means = {}
    seconds = {}
    for name in ((mode,) if single_pass else ("beauty", *passes)):
        target = "beauty" if single_pass else name
        path = folder / (target + ".pfm")
        args = [str(path) if part == "{output}" else part for part in command]
        start = time.perf_counter()
        with (folder / (name + ".log")).open("wb") as log:
            subprocess.run(args, env=dict(os.environ, RT_TRANSPORT_AOV=name),
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        seconds[name] = time.perf_counter() - start
    if single_pass:
        for layer in passes:
            (folder / f"beauty.pfm.{layer}.pfm").rename(folder / f"{layer}.pfm")

    for name in ("beauty", *passes):
        path = folder / (name + ".pfm")
        rgb = read_pfm(path)
        if total is None:
            beauty = rgb
            total = np.zeros_like(rgb)
        else:
            if rgb.shape != total.shape:
                raise ValueError("inconsistent pass resolution")
            total += rgb
        means[name] = float(rgb.mean())
        Image.fromarray(display(rgb, exposure, "aces")).save(folder / (name + ".png"))

    error = total - beauty
    report = dict(command=command, exposure=exposure, mean=means,
                  renderer_seconds=seconds, single_pass=single_pass, layers=passes,
                  max_abs=float(np.max(np.abs(error))),
                  rmse=float(np.sqrt(np.mean(error**2))),
                  closed=bool(np.allclose(total, beauty, rtol=2e-5, atol=2e-6)))
    (folder / "report.json").write_text(json.dumps(report, indent=2))
    print(report)
    if not report["closed"]:
        raise RuntimeError("linear transport passes do not reconstruct beauty")
    with (folder / "combined.pfm").open("wb") as out:
        out.write(f"PF\n{total.shape[1]} {total.shape[0]}\n-1.0\n".encode())
        total[::-1].astype("<f4").tofile(out)
    Image.fromarray(display(total, exposure, "aces")).save(folder / "combined.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lobes", action="store_true", help="capture six primary lobes and camera-visible sources in one render")
    parser.add_argument("--single-pass", action="store_true")
    parser.add_argument("--exr", action="store_true")
    parser.add_argument("--exposure", type=float, default=1)
    parser.add_argument("folder", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    render(args.folder, args.command, args.exposure, args.single_pass, args.lobes)
    if args.exr:
        export_exr(args.folder, LOBES if args.lobes else PASSES)
