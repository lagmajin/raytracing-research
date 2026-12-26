"""Render independent Mitsuba reference halves with explicit CIE 1931 sensor curves."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from reference import metrics, write_pfm
from spectral_scene import SOURCES, patch_masks, spectral_reference


def reference(mi, directory, name, depth, spp, batch, seed):
    start = perf_counter()
    scene = spectral_reference(mi, directory, name, depth)
    prepared = perf_counter()
    halves = []
    for half in range(2):
        accum = None
        for offset in range(0, spp // 2, batch):
            count = min(batch, spp // 2 - offset)
            i = half * ((spp // 2 + batch - 1) // batch) + offset // batch
            image = np.asarray(mi.render(scene, spp=count, seed=seed+i), dtype=np.float64)
            if image.ndim != 3 or image.shape[-1] != 3 or not np.isfinite(image).all():
                raise ValueError("invalid spectral sensor output")
            if accum is None:
                accum = np.zeros_like(image)
            accum += image * count
        halves.append(accum / (spp // 2))
    elapsed = perf_counter() - prepared
    mean = .5 * (halves[0] + halves[1])
    noise = .5 * (halves[0] - halves[1])
    output = directory / f"mi-{name}-d{depth}.pfm"
    write_pfm(output, mean)
    write_pfm(output.with_suffix(".noise.pfm"), noise)
    patches = patch_masks(len(mean))
    result = {"backend": mi.variant(), "version": mi.__version__, "spp": spp,
              "first_seed": seed, "depth": depth, "batch": batch, "source": name,
              "prepare_s": prepared-start, "render_s": elapsed,
              "relative_noise_estimate": metrics(mean+noise, mean)["relative_rmse"],
              "patch_noise_xyz": {k: noise[m].mean(axis=0).tolist() for k, m in patches.items()}}
    output.with_suffix(".json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"{name} depth {depth} spp {spp} relative noise ~{result['relative_noise_estimate']:.4%}"
          f" ({elapsed:.2f} s)", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--variant", default="cuda_ad_spectral")
    parser.add_argument("--spp", type=int, default=32768)
    parser.add_argument("--batch", type=int, default=512)
    parser.add_argument("--depth", nargs="+", type=int, default=[2, 6])
    args = parser.parse_args()
    if args.spp < 2 or args.spp % 2 or args.batch < 1:
        parser.error("spp must be even, batch must be positive")
    import mitsuba as mi
    mi.set_variant(args.variant)
    for d in args.depth:
        for j, lamp in enumerate(SOURCES):
            reference(mi, args.out, lamp, d, args.spp, args.batch, 700000 + 50000*d + 25000*j)
