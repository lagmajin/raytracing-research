"""Compare DXR checker mip selection against independent fixed-mip references."""
import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--scenes", nargs="+", default=["scenes/checker_grazing.rt", "scenes/specular.rt"])
    p.add_argument("--spp", nargs="+", type=int, default=[1, 16, 64])
    p.add_argument("--reference-spp", type=int, default=1024)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--resident", type=int, default=5)
    p.add_argument("--motion", type=float, default=0, help="Translate camera and target along X by this distance")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if min(*a.spp, a.reference_spp, a.seeds, a.resident) < 1:
        p.error("Counts must be positive")
    results = []
    with tempfile.TemporaryDirectory(prefix="ray-cone-path-") as tmp:
        image = Path(tmp) / "image.pfm"

        def render(scene, mode, spp, seed, resident):
            cmd = [a.exe, scene, str(image), str(spp), str(seed), "4", "--no-stats",
                   "--static-no-stats", "--checker", mode, "--camera-iid"]
            if resident:
                cmd += ["--resident", str(resident)]
            start = time.perf_counter()
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            wall = 1000 * (time.perf_counter() - start)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite image")
            stats = json.loads(Path(str(image) + ".json").read_text())
            times = np.asarray(stats["resident_ms"], dtype=float)
            return pixels, stats, times, wall

        for scene in a.scenes:
            ra, _, _, _ = render(scene, "fixed", a.reference_spp, 900001, 0)
            rb, _, _, _ = render(scene, "fixed", a.reference_spp, 900002, 0)
            ca, _, _, _ = render(scene, "cone", a.reference_spp, 900003, 0)
            cb, _, _, _ = render(scene, "cone", a.reference_spp, 900004, 0)
            motion_scene = None
            if a.motion:
                lines = Path(scene).read_text(encoding="utf-8").splitlines()
                for i, line in enumerate(lines):
                    fields = line.split()
                    if fields and fields[0] == "camera":
                        fields[1] = str(float(fields[1]) + a.motion)
                        fields[4] = str(float(fields[4]) + a.motion)
                        lines[i] = " ".join(fields)
                        break
                else:
                    raise ValueError("Missing camera")
                motion_scene = str(Path(tmp) / "moved.rt")
                Path(motion_scene).write_text("\n".join(lines) + "\n", encoding="utf-8")
                ma, _, _, _ = render(motion_scene, "fixed", a.reference_spp, 900001, 0)
                mb, _, _, _ = render(motion_scene, "fixed", a.reference_spp, 900002, 0)
            rows = []
            for spp in a.spp:
                for seed in range(101, 101 + a.seeds):
                    for mode in (["fixed", "cone"] if seed % 2 else ["cone", "fixed"]):
                        im, stats, times, wall = render(scene, mode, spp, seed, a.resident)
                        if times.shape != (a.resident, 2):
                            raise ValueError("Missing resident timings")
                        rows.append(dict(mode=mode, spp=spp, seed=seed,
                            gpu_ms=float(np.median(times[:, 0])),
                            resident_wall_ms=float(np.median(times[:, 1])),
                            process_ms=wall, mse_cross=float(np.mean((im-ra)*(im-rb))),
                            mean=float(im.mean()), adapter=stats["adapter"],
                            texture_bytes=stats["checker_mip_bytes"]))
                        if motion_scene:
                            moved, _, _, _ = render(motion_scene, mode, spp, seed, 0)
                            # Screen-space temporal error, with true image change removed.
                            change = moved-im
                            rows[-1]["temporal_mse_cross"] = float(np.mean(
                                (change-(ma-ra))*(change-(mb-rb))))
            summary = {}
            for spp in a.spp:
                for mode in ("fixed", "cone"):
                    group = [r for r in rows if r["spp"] == spp and r["mode"] == mode]
                    summary[f"{mode}_{spp}"] = dict(
                        gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                        resident_wall_ms=float(np.median([r["resident_wall_ms"] for r in group])),
                        process_ms=float(np.median([r["process_ms"] for r in group])),
                        mse_cross=float(np.mean([r["mse_cross"] for r in group])))
                    if motion_scene:
                        summary[f"{mode}_{spp}"]["temporal_mse_cross"] = float(
                            np.mean([r["temporal_mse_cross"] for r in group]))
            results.append(dict(scene=scene, reference_noise_mse=float(np.mean((ra-rb)**2)/4),
                                reference_energy=float(np.mean(ra*rb)),
                                cone_bias_mse_cross=float(np.mean((ca-ra)*(cb-rb))),
                                cone_mean_difference=float(np.mean((ca+cb-ra-rb)/2)),
                                summary=summary, rows=rows))
    a.output.write_text(json.dumps(dict(reference_spp=a.reference_spp, depth=4, motion=a.motion,
        resident=a.resident, results=results), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
