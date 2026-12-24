"""Measure primary-surface GPU spatial RIS against local RIS and NEE."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_dxr.exe")
    parser.add_argument("--scene", default="scenes/cornell.rt")
    parser.add_argument("--seeds", type=int, default=16)
    parser.add_argument("--reference-spp", type=int, default=2048)
    parser.add_argument("--candidates", type=int, default=8)
    parser.add_argument("--resident", type=int, default=7)
    parser.add_argument("--temporal-shift", type=float, help="Compare two-frame temporal reuse instead of spatial reuse")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.seeds < 2 or args.reference_spp < 1 or not 1 <= args.candidates <= 64 or args.resident < 1:
        parser.error("invalid sample counts")
    with tempfile.TemporaryDirectory(prefix="rt-spatial-") as directory:
        path = Path(directory) / "image.pfm"

        def render(seed, spp, mode, resident):
            cmd = [args.exe, args.scene, str(path), str(spp), str(seed), "4",
                   "--no-stats", "--static-no-stats"]
            if mode == "local":
                cmd += ["--ris-candidates", str(args.candidates)]
            elif mode == "spatial":
                cmd += ["--spatial-ris", str(args.candidates)]
            elif mode == "temporal":
                cmd += ["--temporal-ris", str(args.candidates), str(args.temporal_shift)]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            stats = json.loads(Path(str(path) + ".json").read_text())
            image = read_pfm(path)
            if not np.isfinite(image).all():
                raise ValueError("nonfinite image")
            return image, stats

        a, _ = render(900001, args.reference_spp, "nee", 0)
        b, _ = render(900002, args.reference_spp, "nee", 0)
        reuse = "temporal" if args.temporal_shift is not None else "spatial"
        images = {mode: [] for mode in ("nee", "local", reuse)}
        rows = []
        for seed in range(201, 201 + args.seeds):
            modes = ("nee", "local", reuse) if seed % 2 else (reuse, "local", "nee")
            for mode in modes:
                image, stats = render(seed, 1, mode, args.resident)
                images[mode].append(image)
                times = np.asarray(stats["resident_ms"])
                merge_times = stats["spatial_merge_ms"]
                rows.append(dict(seed=seed, mode=mode, gpu_ms=float(np.median(times[:, 0])),
                                 wall_ms=float(np.median(times[:, 1])),
                                 merge_ms=float(np.median(merge_times)) if merge_times else 0.,
                                 mse_cross=float(np.mean((image-a)*(image-b))),
                                 record_bytes=stats["spatial_record_bytes"],
                                 history_bytes=stats["history_record_bytes"],
                                 history_accepted=stats["history_accepted"],
                                 history_rejected=stats["history_rejected"], adapter=stats["adapter"]))
        summary = {}
        for mode, samples in images.items():
            samples = np.asarray(samples)
            mean = samples.mean(axis=0)
            group = [r for r in rows if r["mode"] == mode]
            summary[mode] = dict(
                gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                wall_ms=float(np.median([r["wall_ms"] for r in group])),
                merge_ms=float(np.median([r["merge_ms"] for r in group])),
                mse_cross=float(np.mean([r["mse_cross"] for r in group])),
                mean_bias_squared_estimate=float(np.mean((mean-a)*(mean-b) -
                    samples.var(axis=0, ddof=1)/args.seeds)))
        result = dict(scene=args.scene, seeds=args.seeds, candidates=args.candidates,
                      reference_spp=args.reference_spp, resident=args.resident, temporal_shift=args.temporal_shift,
                      reference_noise_mse=float(np.mean((a-b)**2)/4), summary=summary, rows=rows)
        text = json.dumps(result, indent=2) + "\n"
        if args.output:
            args.output.write_text(text, encoding="utf-8")
        else:
            print(text, end="")


if __name__ == "__main__":
    main()
