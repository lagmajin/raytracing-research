"""Coupled depth levels for CPU multilevel Monte Carlo."""
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time
import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene

ROOT = Path("out/depth-mlmc")
SIZE = 64
DEPTHS = (2, 4, 6)
PILOT = tuple(range(3101, 3109))
TEST = tuple(range(4101, 4107))
DIRECT_SPP = 32


def run(name):
    folder = ROOT/name
    folder.mkdir(parents=True, exist_ok=True)
    text = (Path("scenes")/(name+".rt")).read_text(encoding="utf-8-sig")
    text = re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {SIZE} {SIZE}", text, count=1)
    text = text.replace("ggxauto ", "ggx ")
    scene = folder/"scene.rt"
    if scene.exists() and scene.read_text(encoding="utf-8") != text:
        raise ValueError("Scene changed; use a new cache directory")
    scene.write_text(text, encoding="utf-8")
    import mitsuba as mi
    mi.set_variant("scalar_rgb")
    refs = []
    model = None
    for seed in (5101, 5102):
        path = folder/f"ref-{seed}.npy"
        if not path.exists():
            if model is None:
                model = mitsuba_scene(read_scene(scene), mi, 6)
            np.save(path, np.array(mi.render(model, spp=2048, seed=seed)))
        refs.append(np.load(path).astype(float))
    a, b = refs

    def render(depth, spp, seed):
        image = folder/f"d{depth}-s{spp}-{seed}.pfm"
        meta = Path(str(image)+".json")
        if not (image.exists() and meta.exists()):
            cmd = [os.environ.get("RT_RENDER_EXE", "build-x64/rt_render.exe"),
                   str(scene), str(image), str(spp), str(seed), str(depth),
                   "--camera-iid", "--light-sampling", "power", "--sah",
                   "--avx2", "--compact8", "--near-auto", "--workers", "8"]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        return read_pfm(image).astype(float), json.loads(meta.read_text())["render_ms"]

    def mse(x):
        return float(np.mean((x-a)*(x-b)))

    pilot = []
    pilot_times = []
    for seed in PILOT:
        levels = [render(d, 4, seed) for d in DEPTHS]
        imgs = [x[0] for x in levels]
        pilot.append([imgs[0], imgs[1]-imgs[0], imgs[2]-imgs[1]])
        pilot_times.append([x[1] for x in levels])
    variance = np.var(np.array(pilot), axis=0, ddof=1).mean(axis=(1, 2, 3))*4
    per_depth = np.median(pilot_times, axis=0)/4
    costs = np.array([per_depth[0], per_depth[0]+per_depth[1], per_depth[1]+per_depth[2]])
    budget = DIRECT_SPP*per_depth[2]
    # Greedy integer allocation by marginal variance reduction per unit cost.
    counts = np.ones(3, dtype=int)
    while True:
        possible = (counts @ costs + costs <= budget) & (counts < 256)
        if not np.any(possible):
            break
        gain = np.where(possible, variance/(counts*(counts+1)*costs), -1)
        counts[int(np.argmax(gain))] += 1
    trials = []
    for seed in TEST:
        base, t0 = render(2, int(counts[0]), seed*10)
        mid_hi, t1h = render(4, int(counts[1]), seed*10+1)
        mid_lo, t1l = render(2, int(counts[1]), seed*10+1)
        top_hi, t2h = render(6, int(counts[2]), seed*10+2)
        top_lo, t2l = render(4, int(counts[2]), seed*10+2)
        direct, td = render(6, DIRECT_SPP, seed*10+3)
        estimate = base+(mid_hi-mid_lo)+(top_hi-top_lo)
        trials.append(dict(seed=seed, mlmc_mse=mse(estimate), direct_mse=mse(direct),
                           mlmc_ms=t0+t1h+t1l+t2h+t2l, direct_ms=td))
    result = dict(scene=name, depths=DEPTHS, pilot_seeds=PILOT, test_seeds=TEST,
                  pilot_variance_per_sample=variance.tolist(), estimated_level_ms=costs.tolist(),
                  budget_ms=float(budget), allocation=counts.tolist(),
                  pilot_render_ms=float(np.sum(pilot_times)), trials=trials)
    (folder/"results.json").write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(name, "counts", counts.tolist(), "MSE and ms",
          [(k, round(statistics.mean(t[k] for t in trials), 6))
           for k in ("mlmc_mse", "direct_mse", "mlmc_ms", "direct_ms")], flush=True)


if __name__ == "__main__":
    for name in ("cornell", "rough"):
        run(name)
