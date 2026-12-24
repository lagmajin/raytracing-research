"""Compare temporal RIS under changes to one previous-frame light material."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--scene", default="scenes/many_lights.rt")
    p.add_argument("--light-index", type=int, default=6)
    p.add_argument("--seeds", type=int, default=16)
    p.add_argument("--reference-spp", type=int, default=2048)
    p.add_argument("--resident", type=int, default=5)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.seeds < 2 or min(a.reference_spp, a.resident) < 1:
        p.error("Invalid sample counts")
    with tempfile.TemporaryDirectory(prefix="dynamic-ris-") as directory:
        image = Path(directory) / "image.pfm"

        def render(seed, spp, scale=None, resident=0, shift=.18):
            cmd = [a.exe, a.scene, str(image), str(spp), str(seed), "4",
                   "--no-stats", "--static-no-stats"]
            if scale is not None:
                cmd += ["--temporal-ris", "8", str(shift), "--previous-light-scale", str(scale),
                        "--previous-light-index", str(a.light_index)]
            elif spp == 1:
                cmd += ["--ris-candidates", "8"]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite image")
            return pixels, json.loads(Path(str(image)+".json").read_text())

        ra, _ = render(920001, a.reference_spp)
        rb, _ = render(920002, a.reference_spp)
        # Same temporal shader, with all history outside the image.
        off, _ = render(201, 1, 0, shift=1e6)
        zero, zstats = render(201, 1, 0)
        if not np.array_equal(off, zero) or zstats["history_accepted"] != 0:
            raise ValueError("Switched-off history must fall back exactly")
        rows, images = [], {}
        modes = [None, 1., .1, 10., 0.]
        for scale in modes:
            images[str(scale)] = []
        for seed in range(201, 201+a.seeds):
            for scale in modes if seed % 2 else reversed(modes):
                pixels, stats = render(seed, 1, scale, a.resident)
                times = np.asarray(stats["resident_ms"])
                images[str(scale)].append(pixels)
                rows.append(dict(seed=seed, previous_scale=scale,
                    gpu_ms=float(np.median(times[:, 0])), wall_ms=float(np.median(times[:, 1])),
                    mse_cross=float(np.mean((pixels-ra)*(pixels-rb))),
                    accepted=stats["history_accepted"], rejected=stats["history_rejected"]))
        summary = {}
        for scale, samples in images.items():
            samples = np.asarray(samples)
            group = [r for r in rows if str(r["previous_scale"]) == scale]
            mean = samples.mean(axis=0)
            summary[scale] = dict(gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                wall_ms=float(np.median([r["wall_ms"] for r in group])),
                mse_cross=float(np.mean([r["mse_cross"] for r in group])),
                bias_squared_estimate=float(np.mean((mean-ra)*(mean-rb) -
                                                    samples.var(axis=0, ddof=1)/a.seeds)),
                variance=float(samples.var(axis=0, ddof=1).mean()),
                accepted=float(np.mean([r["accepted"] for r in group])))
        result = dict(scene=a.scene, light_index=a.light_index, seeds=a.seeds,
            reference_spp=a.reference_spp, reference_noise_mse=float(np.mean((ra-rb)**2)/4),
            summary=summary, rows=rows)
        a.output.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
