"""Compare temporal RIS with a moving previous-frame diffuse sphere."""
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
    p.add_argument("--scene", default="scenes/cornell.rt")
    p.add_argument("--seeds", type=int, default=24)
    p.add_argument("--reference-spp", type=int, default=2048)
    p.add_argument("--resident", type=int, default=7)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.seeds < 2 or min(a.reference_spp, a.resident) < 1:
        p.error("Invalid sample counts")
    with tempfile.TemporaryDirectory(prefix="moving-ris-") as directory:
        image = Path(directory) / "image.pfm"

        def render(seed, spp, mode, resident=0):
            cmd = [a.exe, a.scene, str(image), str(spp), str(seed), "4",
                   "--no-stats", "--static-no-stats"]
            if mode == "local":
                cmd += ["--ris-candidates", "8"]
            elif mode != "nee":
                cmd += ["--temporal-ris", "8", ".18"]
                if mode != "static":
                    cmd += ["--previous-sphere-shift", str(mode)]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite image")
            return pixels, json.loads(Path(str(image)+".json").read_text())

        ra, _ = render(930001, a.reference_spp, "nee")
        rb, _ = render(930002, a.reference_spp, "nee")
        static, _ = render(701, 1, "static")
        zero, _ = render(701, 1, 0)
        if not np.array_equal(static, zero):
            raise ValueError("Zero shift must match static history")
        rows, samples = [], {}
        modes = ["local", "static", .7, -.7]
        for mode in modes:
            samples[str(mode)] = []
        for seed in range(301, 301+a.seeds):
            for mode in modes if seed % 2 else reversed(modes):
                pixels, stats = render(seed, 1, mode, a.resident)
                times = np.asarray(stats["resident_ms"])
                samples[str(mode)].append(pixels)
                rows.append(dict(seed=seed, mode=mode, gpu_ms=float(np.median(times[:, 0])),
                    wall_ms=float(np.median(times[:, 1])), mse_cross=float(np.mean((pixels-ra)*(pixels-rb))),
                    accepted=stats["history_accepted"], rejected=stats["history_rejected"],
                    moving_rejected=stats["history_moving_rejected"],
                    primitive_mismatch=stats["history_primitive_mismatch"],
                    previous_as_bytes=stats["previous_as_bytes"], as_update_ms=stats["gpu_previous_as_ms"]))
        summary = {}
        for mode, images in samples.items():
            images = np.asarray(images)
            group = [r for r in rows if str(r["mode"]) == mode]
            mean = images.mean(axis=0)
            summary[mode] = {k: float(np.median([r[k] for r in group])) for k in
                             ("gpu_ms", "wall_ms", "accepted", "rejected", "moving_rejected",
                              "primitive_mismatch", "previous_as_bytes", "as_update_ms")}
            summary[mode].update(mse_cross=float(np.mean([r["mse_cross"] for r in group])),
                bias_squared_estimate=float(np.mean((mean-ra)*(mean-rb) -
                                                    images.var(axis=0, ddof=1)/a.seeds)))
        result = dict(scene=a.scene, seeds=a.seeds, reference_spp=a.reference_spp,
            reference_noise_mse=float(np.mean((ra-rb)**2)/4), zero_shift_identical=True,
            summary=summary, rows=rows)
        a.output.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
