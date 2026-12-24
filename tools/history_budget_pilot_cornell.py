"""Reference-free pilot selection, evaluated against independent Mitsuba."""
import json
import os
from pathlib import Path
import subprocess
import time

import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene, write_pfm

root = Path(os.environ.get("HISTORY_PILOT_CACHE", "out/history-budget-pilot"))
root.mkdir(parents=True, exist_ok=True)
refpath = root / "reference.pfm"
if not refpath.exists():
    import mitsuba as mi
    mi.set_variant("scalar_rgb")
    world = mitsuba_scene(read_scene("scenes/cornell.rt"), mi, 6)
    refs = [np.array(mi.render(world, spp=2048, seed=s)) for s in (12501, 12502)]
    write_pfm(refpath, np.mean(refs, axis=0))
reference = read_pfm(refpath).astype(float)
offsets = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1)]
allocations = (0, 2, 5)
pilot_seeds = (1801, 1802, 1803)
test_seeds = (1901, 1902, 1903, 1904, 1905, 1906)

def samples(seed):
    cache = root / f"{seed}.npz"
    if cache.exists():
        data = np.load(cache)
        return data["images"], data["times"]
    images, times = [], []
    # First 11 images supply the candidates. Last two are independent
    # fresh estimates used only for pilot scoring.
    for j in range(13):
        path = root / "sample.pfm"
        subprocess.run(["build-x64/rt_render.exe", "scenes/cornell.rt", str(path),
                        "1", str(seed*100+j), "6"], check=True, stdout=subprocess.DEVNULL)
        images.append(read_pfm(path).astype(float))
        times.append(json.loads(Path(str(path)+".json").read_text())["render_ms"])
    np.savez(cache, images=images, times=times)
    return np.array(images), np.array(times)

def estimate(images, nt, scenario):
    gain = 1 if scenario == "steady" else .25
    history_gain = .25 if scenario == "step-scaled" else 1
    current = images[:6]*gain
    padded = np.pad(current, ((0, 0), (1, 1), (1, 1), (0, 0)), mode="reflect")
    total = current[0].copy()
    for j, (dx, dy) in enumerate(offsets[:5-nt]):
        total += padded[j+1, 1+dy:65+dy, 1+dx:65+dx]
    if nt:
        total += images[6:6+nt].sum(axis=0)*history_gain
    return total/6

data = {s: samples(s) for s in pilot_seeds+test_seeds}
results = {}
for scenario in ("steady", "step-raw", "step-scaled"):
    gain = 1 if scenario == "steady" else .25
    target = reference*gain
    pilot_scores = []
    pilot_score_ms = []
    for seed in pilot_seeds:
        images, times = data[seed]
        a, b = images[11]*gain, images[12]*gain
        start = time.perf_counter()
        scores = {}
        for nt in allocations:
            x = estimate(images, nt, scenario)
            # A and B are independent of each other and of the candidate.
            scores[str(nt)] = float(np.mean((x-a)*(x-b)))
        pilot_scores.append(scores)
        pilot_score_ms.append((time.perf_counter()-start)*1000)
    selections = {}
    for n in (1, 3):
        scores = {str(nt): float(np.mean([p[str(nt)] for p in pilot_scores[:n]]))
                  for nt in allocations}
        selections[str(n)] = dict(scores=scores, selected=min(scores, key=scores.get))
    test = []
    for seed in test_seeds:
        images, times = data[seed]
        mses, blend = {}, {}
        for nt in allocations:
            start = time.perf_counter()
            x = estimate(images, nt, scenario)
            blend[str(nt)] = (time.perf_counter()-start)*1000
            mses[str(nt)] = float(np.mean((x-target)**2))
        oracle = min(mses, key=mses.get)
        test.append(dict(seed=seed, mse=mses, oracle=oracle, blend_ms=blend,
                         candidate_render_ms={
                             str(nt): float(times[0]+sum(times[1:6-nt])+sum(times[6:6+nt]))
                             for nt in allocations}))
    aggregate = {str(nt): float(np.mean([r["mse"][str(nt)] for r in test]))
                 for nt in allocations}
    for n, sel in selections.items():
        chosen = sel["selected"]
        sel["test_mse"] = aggregate[chosen]
        sel["aggregate_oracle"] = min(aggregate, key=aggregate.get)
        sel["failed_seeds"] = sum(r["oracle"] != chosen for r in test)
        sel["regret"] = aggregate[chosen]-min(aggregate.values())
        # Pilot evaluates all candidates and two fresh images per seed.
        sel["pilot_render_ms"] = float(sum(sum(data[s][1]) for s in pilot_seeds[:int(n)]))
        sel["pilot_score_ms"] = float(sum(pilot_score_ms[:int(n)]))
    singles = []
    for seed, scores in zip(pilot_seeds, pilot_scores):
        chosen = min(scores, key=scores.get)
        singles.append(dict(seed=seed, selected=chosen, test_mse=aggregate[chosen],
                            failed_seeds=sum(r["oracle"] != chosen for r in test),
                            regret=aggregate[chosen]-min(aggregate.values())))
    results[scenario] = dict(pilot_scores=pilot_scores, selections=selections,
                             single_pilot_trials=singles, test_aggregate=aggregate, test=test)
out = dict(pilot_seeds=pilot_seeds, test_seeds=test_seeds, results=results)
Path("docs/measurements/history-budget-pilot-cornell.json").write_text(
    json.dumps(out, indent=2)+"\n", encoding="utf-8")
for scenario, result in results.items():
    print(scenario, result["test_aggregate"])
    for n, sel in result["selections"].items():
        print("pilot", n, sel)
