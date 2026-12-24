"""Compare D3D12 Ray Cone sampling with the analytic CPU probe."""
import argparse
import json
import re
import statistics
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpu", default="build-agility/rt_ray_cone_gpu.exe")
    parser.add_argument("--cpu", default="build-agility/rt_ray_cone_probe.exe")
    parser.add_argument("--trials", type=int, default=7)
    parser.add_argument("--reference-side", type=int, default=32)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.trials < 3 or not 1 <= args.reference_side <= 64:
        parser.error("invalid trial or reference count")
    rows = []
    with tempfile.TemporaryDirectory(prefix="ray-cone-") as temp:
        root = Path(temp)
        for mode in ("floor", "mirror"):
            for angle in (5, 15, 30, 60):
                cpu = str(root / "cpu")
                gpu = str(root / "gpu")
                subprocess.run([args.cpu, str(args.reference_side), cpu, str(angle), mode],
                               check=True, stdout=subprocess.DEVNULL)
                ref = read_pfm(Path(cpu + "-reference.pfm"))
                cpu_fixed = read_pfm(Path(cpu + "-fixed.pfm"))
                times = {m: [] for m in ("fixed", "cone", "differential", "manual", "precise")}
                for _ in range(args.trials):
                    output = subprocess.check_output([args.gpu, gpu, str(angle), mode], text=True)
                    for method in times:
                        times[method].append(float(re.search(rf"{method}_ms=([\d.eE+-]+)", output)[1]))
                metrics = {}
                for method in times:
                    image = read_pfm(Path(gpu + "-" + method + ".pfm"))
                    if not np.isfinite(image).all():
                        raise ValueError("nonfinite GPU image")
                    metrics[method] = dict(relative_rmse=float(np.sqrt(np.mean((image-ref)**2)/np.mean(ref**2))),
                                           cpu_fixed_rmse=float(np.sqrt(np.mean((image-cpu_fixed)**2))) if method in
                                               ("fixed", "manual", "precise") else None,
                                           median_ms=statistics.median(times[method]), gpu_ms=times[method])
                rows.append(dict(mode=mode, angle=angle, metrics=metrics))
    args.output.write_text(json.dumps(dict(adapter=output.split(" mode=")[0], trials=args.trials,
        reference_side=args.reference_side, dispatch_repeats=64, rows=rows), indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
