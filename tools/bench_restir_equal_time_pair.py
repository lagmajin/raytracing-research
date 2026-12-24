"""Paired, alternating GPU-time comparison of NEE and an RIS sample budget."""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def read_pfm(path: Path) -> np.ndarray:
    with path.open("rb") as f:
        if f.readline().strip() != b"PF":
            raise ValueError("Expected RGB PFM")
        width, height = map(int, f.readline().split())
        scale = float(f.readline())
        dtype = "<f4" if scale < 0 else ">f4"
        return np.fromfile(f, dtype=dtype).reshape(height, width, 3).astype(np.float64)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_dxr.exe")
    parser.add_argument("--scene", required=True)
    parser.add_argument("--nee-spp", type=int, default=16)
    parser.add_argument("--ris-spp", type=int, default=10)
    parser.add_argument("--ris-candidates", type=int, default=8)
    parser.add_argument("--reference-spp", type=int, default=2048)
    parser.add_argument("--seeds", type=int, default=12)
    parser.add_argument("--resident", type=int, default=7)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.nee_spp, args.ris_spp, args.reference_spp, args.seeds,
           args.resident, args.depth, args.ris_candidates) < 1:
        parser.error("sample counts, repetitions and depth must be positive")

    with tempfile.TemporaryDirectory(prefix="rt-ris-paired-") as directory:
        image = Path(directory) / "image.pfm"

        def render(seed: int, spp: int, candidates: int, resident: int):
            command = [args.exe, args.scene, str(image), str(spp), str(seed), str(args.depth),
                       "--no-stats", "--static-no-stats"]
            if candidates:
                command += ["--ris-candidates", str(candidates)]
            if resident:
                command += ["--resident", str(resident)]
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            stats = json.loads(Path(str(image) + ".json").read_text())
            if resident:
                times = np.asarray(stats["resident_ms"], dtype=np.float64)
                if times.shape != (resident, 2) or not np.isfinite(times).all():
                    raise ValueError("Missing or invalid resident timings")
                gpu_ms, wall_ms = float(np.median(times[:, 0])), float(np.median(times[:, 1]))
            else:
                gpu_ms = wall_ms = 0.0
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite render")
            return pixels, gpu_ms, wall_ms, stats

        ref_a, *_ = render(900001, args.reference_spp, 0, 0)
        ref_b, *_ = render(900002, args.reference_spp, 0, 0)
        reference_energy = float(np.mean(ref_a * ref_b))
        if not np.isfinite(reference_energy) or reference_energy <= 0:
            raise ValueError("Reference energy must be positive and finite")

        rows = []
        for seed in range(101, 101 + args.seeds):
            modes = [("nee", 0, args.nee_spp),
                     ("ris", args.ris_candidates, args.ris_spp)]
            random.Random(seed).shuffle(modes)
            records = {}
            for name, candidates, spp in modes:
                pixels, gpu_ms, wall_ms, stats = render(seed, spp, candidates, args.resident)
                cross_mse = float(np.mean((pixels - ref_a) * (pixels - ref_b)))
                records[name] = dict(spp=spp, candidates=candidates, gpu_ms=gpu_ms,
                                     wall_ms=wall_ms, cross_mse=cross_mse,
                                     normalized_cross_mse=cross_mse / reference_energy,
                                     adapter=stats["adapter"])
            rows.append({"seed": seed, "order": [m[0] for m in modes], **records,
                         "ris_over_nee_gpu_time": records["ris"]["gpu_ms"] / records["nee"]["gpu_ms"]})

    nee = np.asarray([r["nee"]["normalized_cross_mse"] for r in rows])
    ris = np.asarray([r["ris"]["normalized_cross_mse"] for r in rows])
    time_ratio = np.asarray([r["ris_over_nee_gpu_time"] for r in rows])
    wall_ratio = np.asarray([r["ris"]["wall_ms"] / r["nee"]["wall_ms"] for r in rows])
    rng = np.random.default_rng(81723)
    indices = rng.integers(0, len(rows), size=(50000, len(rows)))
    mse_ratio_bootstrap = ris[indices].mean(axis=1) / nee[indices].mean(axis=1)
    result = {
        "scene": args.scene,
        "adapter": rows[0]["nee"]["adapter"],
        "reference_spp": args.reference_spp,
        "reference_energy": reference_energy,
        "reference_noise_cross_mse": float(np.mean((ref_a - ref_b) ** 2) / 4),
        "seeds": args.seeds,
        "resident": args.resident,
        "rows": rows,
        "summary": {
            "nee_gpu_ms_median": float(np.median([r["nee"]["gpu_ms"] for r in rows])),
            "ris_gpu_ms_median": float(np.median([r["ris"]["gpu_ms"] for r in rows])),
            "ris_over_nee_gpu_time_median": float(np.median(time_ratio)),
            "ris_over_nee_gpu_time_seed_p05_p95": [float(x) for x in np.quantile(time_ratio, [0.05, 0.95])],
            "nee_wall_ms_median": float(np.median([r["nee"]["wall_ms"] for r in rows])),
            "ris_wall_ms_median": float(np.median([r["ris"]["wall_ms"] for r in rows])),
            "ris_over_nee_wall_time_median": float(np.median(wall_ratio)),
            "ris_over_nee_wall_time_seed_p05_p95": [float(x) for x in np.quantile(wall_ratio, [0.05, 0.95])],
            "nee_normalized_cross_mse_mean": float(nee.mean()),
            "ris_normalized_cross_mse_mean": float(ris.mean()),
            "ris_over_nee_mse_ratio": float(ris.mean() / nee.mean()),
            "ris_over_nee_mse_ratio_paired_bootstrap_95": [float(x) for x in np.quantile(mse_ratio_bootstrap, [0.025, 0.975])],
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
