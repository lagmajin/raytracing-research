"""Compare initial DXR RIS with ordinary NEE using independent image references."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def read_pfm(path):
    with path.open("rb") as f:
        if f.readline().strip() != b"PF":
            raise ValueError("Expected RGB PFM")
        width, height = map(int, f.readline().split())
        scale = float(f.readline())
        return np.fromfile(f, dtype="<f4" if scale < 0 else ">f4").reshape(height, width, 3).astype(float)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_dxr.exe")
    parser.add_argument("--scene", default="scenes/cornell.rt")
    parser.add_argument("--spp", type=int, default=16)
    parser.add_argument("--reference-spp", type=int, default=2048)
    parser.add_argument("--seeds", type=int, default=4)
    parser.add_argument("--resident", type=int, default=7)
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--ris-spp", default="", help="Additional M=8 spp values, comma separated")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.spp, args.reference_spp, args.seeds, args.resident, args.depth) < 1:
        parser.error("sample counts, repetitions and depth must be positive")
    sweep_spp = sorted(set(int(x) for x in args.ris_spp.split(",") if x))
    if any(x < 1 for x in sweep_spp):
        parser.error("RIS spp values must be positive")

    with tempfile.TemporaryDirectory(prefix="rt-ris-") as directory:
        image = Path(directory) / "image.pfm"

        def render(seed, spp, count, resident):
            cmd = [args.exe, args.scene, str(image), str(spp), str(seed), str(args.depth),
                   "--no-stats", "--static-no-stats"]
            if count:
                cmd += ["--ris-candidates", str(count)]
            if resident:
                cmd += ["--resident", str(resident)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            stats = json.loads(Path(str(image) + ".json").read_text())
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite render")
            return pixels, stats

        ref_a, _ = render(900001, args.reference_spp, 0, 0)
        ref_b, _ = render(900002, args.reference_spp, 0, 0)
        energy = float(np.mean(ref_a * ref_b))
        rows = []
        for seed in range(101, 101 + args.seeds):
            # Reverse the order on alternate seeds to reduce ordering effects.
            counts = [0, 1, 4, 8]
            if seed % 2 == 0:
                counts.reverse()
            images = {}
            for count in counts:
                pixels, stats = render(seed, args.spp, count, args.resident)
                times = np.asarray(stats["resident_ms"], dtype=float)
                if times.shape != (args.resident, 2):
                    raise ValueError("Missing resident GPU/wall timings")
                row = dict(seed=seed, candidates=count, gpu_ms=float(np.median(times[:, 0])),
                           wall_ms=float(np.median(times[:, 1])),
                           mse_cross=float(np.mean((pixels-ref_a)*(pixels-ref_b))),
                           mean=float(pixels.mean()), adapter=stats["adapter"])
                if count in (0, 1):
                    images[count] = pixels
                rows.append(row)
            delta = float(np.max(np.abs(images[0]-images[1])))
            if delta != 0:
                raise ValueError(f"M=1 differs from baseline: {delta}")
            for spp in sweep_spp:
                if spp == args.spp:
                    continue
                pixels, stats = render(seed, spp, 8, args.resident)
                times = np.asarray(stats["resident_ms"], dtype=float)
                rows.append(dict(seed=seed, candidates=8, spp=spp,
                                 gpu_ms=float(np.median(times[:, 0])),
                                 wall_ms=float(np.median(times[:, 1])),
                                 mse_cross=float(np.mean((pixels-ref_a)*(pixels-ref_b))),
                                 mean=float(pixels.mean()), adapter=stats["adapter"]))
        result = dict(scene=args.scene, spp=args.spp, reference_spp=args.reference_spp,
                      depth=args.depth, resident=args.resident, reference_energy=energy,
                      reference_noise_mse=float(np.mean((ref_a-ref_b)**2)/4), rows=rows)
        def summarize(group):
            return dict(gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                        wall_ms=float(np.median([r["wall_ms"] for r in group])),
                        mse_cross=float(np.mean([r["mse_cross"] for r in group])))

        result["summary"] = {str(count): summarize([r for r in rows if r["candidates"] == count
                                                   and r.get("spp", args.spp) == args.spp])
                             for count in (0, 1, 4, 8)}
        result["ris_spp_sweep"] = {
            str(spp): summarize([r for r in rows if r["candidates"] == 8 and r.get("spp", args.spp) == spp])
            for spp in sorted(set(sweep_spp + [args.spp]))
        }
        result["relative_mse"] = {
            key: value["mse_cross"]/energy for key, value in result["summary"].items()
        } if energy > 0 else {}
        output = json.dumps(result, indent=2) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
        else:
            print(output, end="")


if __name__ == "__main__":
    main()
