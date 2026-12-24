"""Haar shrinkage on emission-separated Monte Carlo render residuals."""
import json
import os
from pathlib import Path
import subprocess
import time
import numpy as np
from bench_oidn import SEEDS, SIZE, prepare, references, quality
from reference import read_pfm


def transform(image, levels=5):
    a = image.copy()
    bands = []
    for lev in range(levels):
        size = SIZE >> lev
        x = a[:size, :size].copy()
        p, q, r, s = x[::2, ::2], x[::2, 1::2], x[1::2, ::2], x[1::2, 1::2]
        bands.append(((p+q-r-s)*.5, (p-q+r-s)*.5, (p-q-r+s)*.5))
        a[:size//2, :size//2] = (p+q+r+s)*.5
    return a[:SIZE >> levels, :SIZE >> levels].copy(), bands


def inverse(low, bands):
    a = low.copy()
    for h, v, d in reversed(bands):
        out = np.empty((a.shape[0]*2, a.shape[1]*2, a.shape[2]), dtype=a.dtype)
        out[::2, ::2] = (a+h+v+d)*.5
        out[::2, 1::2] = (a+h-v-d)*.5
        out[1::2, ::2] = (a-h+v-d)*.5
        out[1::2, 1::2] = (a-h-v+d)*.5
        a = out
    return a


def shrink(low, bands, mode):
    sigma = np.median(np.abs(bands[0][2]), axis=(0, 1), keepdims=True)/.67448975
    result = []
    for group in bands:
        filtered = []
        for band in group:
            if mode == "bayes":
                signal = np.sqrt(np.maximum(np.mean(band**2, axis=(0, 1), keepdims=True)-sigma**2, 0))
                threshold = sigma**2 / np.maximum(signal, 1e-12)
            else:
                threshold = sigma*np.sqrt(2*np.log(SIZE*SIZE))*(.5 if mode == "half" else 1)
            filtered.append(np.sign(band)*np.maximum(np.abs(band)-threshold, 0))
        result.append(filtered)
    return inverse(low, result)


def run(name):
    scene, source = prepare(name)
    a, b = references(scene, source)
    ref = (a+b)*.5
    gradient = np.zeros(ref.shape[:2])
    gradient[1:] += np.sum((ref[1:]-ref[:-1])**2, axis=2)
    gradient[:, 1:] += np.sum((ref[:, 1:]-ref[:, :-1])**2, axis=2)
    edge = gradient >= np.quantile(gradient, .9)
    folder = Path("out/haar-denoise")/name
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for spp in (4, 16, 64):
        for seed in SEEDS:
            raw = read_pfm(source/f"{spp}-{seed}.pfm")
            ep = folder/"emission.raw"
            subprocess.run([os.environ.get("OIDN_EMISSION_EXE", "build/oidn_emission.exe"),
                            str(scene), str(spp), str(seed), str(ep)], check=True, stdout=subprocess.DEVNULL)
            emission = np.fromfile(ep, "<f4").reshape(raw.shape).astype(float)
            if np.min(raw-emission) < -1e-5:
                raise AssertionError("Emission exceeds beauty")
            residual = np.maximum(raw-emission, 0)
            low, bands = transform(residual)
            assert np.max(np.abs(inverse(low, bands)-residual)) < 1e-10
            for mode in ("half", "universal", "bayes"):
                start = time.perf_counter()
                low, bands = transform(residual)
                den = np.maximum(shrink(low, bands, mode), 0)+emission
                elapsed = (time.perf_counter()-start)*1000
                rows.append(dict(scene=name, spp=spp, seed=seed, mode=mode,
                                 filter_ms=elapsed, quality=quality(den, a, b, edge)))
        print(name, spp, "complete", flush=True)
    (folder/"results.json").write_text(json.dumps(rows, indent=1)+"\n", encoding="utf-8")


if __name__ == "__main__":
    for name in ("cornell", "many_lights", "rough"):
        run(name)
