"""Measure local RIS and NEE at fixed NEE image-quality targets."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def compare(rows, targets, rng):
    seeds = sorted({r["seed"] for r in rows})
    modes = sorted({r["candidates"] for r in rows})
    spp = sorted({r["spp"] for r in rows})
    lookup = {(r["candidates"], r["spp"], r["seed"]): r for r in rows}
    draws = rng.integers(0, len(seeds), size=(4000, len(seeds)))
    result = {}
    for target in targets:
        base = [lookup[0, target, s] for s in seeds]
        options = {}
        for m in modes:
            if not m:
                continue
            points = {}
            for n in spp:
                group = [lookup[m, n, s] for s in seeds]
                delta = np.array([a["mse_cross"]-b["mse_cross"] for a,b in zip(group,base)])
                points[str(n)] = dict(delta=float(delta.mean()),
                    ci95=np.quantile(delta[draws].mean(axis=1), [.025, .975]).tolist(),
                    gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                    wall_ms=float(np.median([r["wall_ms"] for r in group])))
            eligible = [n for n,p in points.items() if p["ci95"][1] <= 0]
            best = min(eligible, key=lambda n: points[n]["gpu_ms"]) if eligible else None
            options[str(m)] = dict(best_supported_spp=best, points=points)
        result[str(target)] = dict(fixed_gpu_ms=float(np.median([r["gpu_ms"] for r in base])),
            fixed_wall_ms=float(np.median([r["wall_ms"] for r in base])), options=options)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--scenes", nargs="+", default=["scenes/cornell.rt", "scenes/many_lights.rt"])
    p.add_argument("--spp", nargs="+", type=int, default=[1,2,4,8,16,32,64])
    p.add_argument("--candidates", nargs="+", type=int, default=[4,8,16,32])
    p.add_argument("--targets", nargs="+", type=int, default=[8,32,64])
    p.add_argument("--seeds", type=int, default=6)
    p.add_argument("--reference-spp", type=int, default=2048)
    p.add_argument("--resident", type=int, default=7)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.seeds < 2 or min(a.reference_spp, a.resident, *a.spp) < 1 or \
       any(m < 1 or m > 64 for m in a.candidates) or not set(a.targets) <= set(a.spp):
        p.error("Invalid counts or targets")
    results = []
    rng = np.random.default_rng(1841)
    with tempfile.TemporaryDirectory(prefix="ris-quality-") as directory:
        image = Path(directory) / "image.pfm"

        def render(scene, seed, spp, m, resident=0):
            cmd = [a.exe, scene, str(image), str(spp), str(seed), "4",
                   "--no-stats", "--static-no-stats"]
            if m:
                cmd += ["--ris-candidates", str(m)]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite image")
            stats = json.loads(Path(str(image)+".json").read_text())
            return pixels, np.asarray(stats["resident_ms"])

        for scene in a.scenes:
            ra, _ = render(scene, 940001, a.reference_spp, 0)
            rb, _ = render(scene, 940002, a.reference_spp, 0)
            rows = []
            for seed in range(401, 401+a.seeds):
                for spp in a.spp:
                    order = [0, *a.candidates]
                    if seed % 2 == 0:
                        order.reverse()
                    for m in order:
                        im, times = render(scene, seed, spp, m, a.resident)
                        rows.append(dict(seed=seed, spp=spp, candidates=m,
                            gpu_ms=float(np.median(times[:, 0])),
                            wall_ms=float(np.median(times[:, 1])),
                            mse_cross=float(np.mean((im-ra)*(im-rb)))))
            results.append(dict(scene=scene, reference_noise_mse=float(np.mean((ra-rb)**2)/4),
                                targets=compare(rows, a.targets, rng), rows=rows))
    a.output.write_text(json.dumps(dict(seeds=a.seeds, reference_spp=a.reference_spp,
        resident=a.resident, results=results), indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
