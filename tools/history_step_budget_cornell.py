"""Offline equal-sample-budget Cornell spatial/history allocation experiment."""
import json
import os
from pathlib import Path
import subprocess
import time

import mitsuba as mi
import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene, write_pfm

root = Path(os.environ.get("HISTORY_BUDGET_CACHE", "out/history-step-budget"))
root.mkdir(parents=True, exist_ok=True)
mi.set_variant("scalar_rgb")
scene = Path("scenes/cornell.rt")
refpath = root / "reference.pfm"
if not refpath.exists():
    world = mitsuba_scene(read_scene(scene), mi, 6)
    refs = [np.array(mi.render(world, spp=2048, seed=s)) for s in (12501, 12502)]
    write_pfm(refpath, np.mean(refs, axis=0))
reference = read_pfm(refpath).astype(float)
offsets = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1)]

def samples(seed):
    cache = root / f"seed-{seed}.npz"
    if cache.exists():
        data = np.load(cache)
        return data["images"], data["times"]
    images, times = [], []
    for j in range(11):
        path = root / "sample.pfm"
        subprocess.run(["build-x64/rt_render.exe", str(scene), str(path), "1",
                        str(seed*100+j), "6"], check=True, stdout=subprocess.DEVNULL)
        images.append(read_pfm(path).astype(float))
        times.append(json.loads(Path(str(path)+".json").read_text())["render_ms"])
    np.savez(cache, images=images, times=times)
    return np.array(images), np.array(times)

def columns(images, nt, scenario):
    current_gain = 1 if scenario == "steady" else .25
    current = images[:6]*current_gain
    padded = np.pad(current, ((0, 0), (1, 1), (1, 1), (0, 0)), mode="reflect")
    spatial = [padded[j+1, 1+dy:1+dy+64, 1+dx:1+dx+64]
               for j, (dx, dy) in enumerate(offsets[:5-nt])]
    hist_gain = .25 if scenario == "step-scaled" else 1
    cols = [current[0]]
    if spatial:
        cols.append(np.mean(spatial, axis=0))
    if nt:
        cols.append(np.mean(images[6:6+nt], axis=0)*hist_gain)
    return np.array(cols)

def fit(cols, target):
    # Nonnegative simplex grid, fitted on training images only.
    d = (cols-target).reshape(len(cols), -1)
    cov = d @ d.T / d.shape[1]
    candidates = []
    for i in range(21):
        for j in range(21-i) if len(cols) == 3 else [20-i]:
            w = np.array([i, j, 20-i-j] if len(cols) == 3 else [i, j])/20
            candidates.append((float(w @ cov @ w), w))
    return min(candidates, key=lambda pair: pair[0])

train_seeds = [1301, 1302, 1303]
test_seeds = list(range(1401, 1407))
all_samples = {s: samples(s) for s in train_seeds+test_seeds}
results = {}
for scenario in ("steady", "step-raw", "step-scaled"):
    target = reference*(1 if scenario == "steady" else .25)
    candidates = {}
    for nt in (0, 2, 5):
        # nt=0 uses current + spatial, nt=5 uses current + history.
        train = np.concatenate([columns(all_samples[s][0], nt, scenario)
                                for s in train_seeds], axis=1)
        # Concatenate along rows of the images; replicate the target.
        train_target = np.concatenate([target for _ in train_seeds], axis=0)
        loss, w = fit(train, train_target)
        runs = []
        for s in test_seeds:
            images, times = all_samples[s]
            t = time.perf_counter()
            estimate = np.einsum("i,ihwc->hwc", w, columns(images, nt, scenario))
            blend_ms = (time.perf_counter()-t)*1000
            mse = float(np.mean((estimate-target)**2))
            spatial_ms = float(sum(times[1:6-nt]))
            history_ms = float(sum(times[6:6+nt]))
            render_ms = float(times[0]+spatial_ms+history_ms)
            runs.append(dict(seed=s, mse=mse, render_ms=render_ms, blend_ms=blend_ms,
                             spatial_ms=spatial_ms, history_ms=history_ms,
                             incremental_ms=float(times[0]+spatial_ms+blend_ms)))
        candidates[str(nt)] = dict(train_mse=loss, weights=w.tolist(), runs=runs,
                                   test_mse=float(np.mean([r["mse"] for r in runs])))
    selected = min(candidates, key=lambda k: candidates[k]["train_mse"])
    oracle = min(candidates, key=lambda k: candidates[k]["test_mse"])
    per_seed = []
    for i, s in enumerate(test_seeds):
        best = min(candidates, key=lambda k: candidates[k]["runs"][i]["mse"])
        images, times = all_samples[s]
        gain = 1 if scenario == "steady" else .25
        fresh = np.mean(images[:6], axis=0)*gain
        per_seed.append(dict(seed=s, best=best, failed=best != selected,
                             fresh_mse=float(np.mean((fresh-target)**2)),
                             fresh_ms=float(sum(times[:6]))))
    results[scenario] = dict(selected=selected, test_best=oracle,
                             selection_failed=selected != oracle, per_seed=per_seed,
                             candidates=candidates)
out = dict(train_seeds=train_seeds, test_seeds=test_seeds,
           training_render_ms=float(sum(sum(all_samples[s][1]) for s in train_seeds)),
           results=results)
Path("docs/measurements/history-step-budget-cornell.json").write_text(
    json.dumps(out, indent=2)+"\n", encoding="utf-8")
for scenario, result in results.items():
    print(scenario, "selected", result["selected"], "test best", result["test_best"])
    for nt, c in result["candidates"].items():
        print(nt, c["weights"], c["test_mse"],
              np.mean([r["render_ms"] for r in c["runs"]]))
