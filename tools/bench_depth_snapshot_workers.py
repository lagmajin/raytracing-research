import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene

root = Path("out/depth-snapshot-workers")
root.mkdir(parents=True, exist_ok=True)
exe = os.environ.get("DEPTH_WORKERS_EXE", "out/depth_snapshot_workers.exe")
results = {}
for name in ("cornell", "rough"):
    folder = root/name
    folder.mkdir(exist_ok=True)
    text = (Path("scenes")/(name+".rt")).read_text(encoding="utf-8-sig")
    text = re.sub(r"(?m)^size\s+\d+\s+\d+", "size 64 64", text, count=1)
    text = text.replace("ggxauto ", "ggx ")
    scene = folder/"scene.rt"
    scene.write_text(text, encoding="utf-8")
    refs = []
    for seed in (5101, 5102):
        path = folder/f"ref-{seed}.npy"
        if not path.exists():
            import mitsuba as mi
            mi.set_variant("scalar_rgb")
            world = mitsuba_scene(read_scene(scene), mi, 6)
            np.save(path, np.array(mi.render(world, spp=2048, seed=seed)))
        refs.append(np.load(path).astype(float))
    a, b = refs
    def render(mode, seed, counts, workers):
        path = folder/"frame.pfm"
        start = time.perf_counter()
        raw = subprocess.check_output([exe, str(scene), str(path), mode, str(seed),
                                       *map(str, counts), str(workers)], text=True)
        image = read_pfm(path).astype(float)
        return image, dict(json.loads(raw), wall_ms=(time.perf_counter()-start)*1000)
    render("verify", 8401, (2, 2, 2), 8)
    pilot, pilot_stats = [], []
    for seed in range(8301, 8309):
        levels, times = [], []
        for d in (2, 4, 6):
            image, stat = render(f"depth{d}", seed, (4, 1, 1), 8)
            levels.append(image)
            times.append(stat)
        pilot.append([levels[0], levels[1]-levels[0], levels[2]-levels[1]])
        pilot_stats.append(times)
    variance = np.var(np.array(pilot), axis=0, ddof=1).mean(axis=(1, 2, 3))*4
    costs = np.median([[x["render_ms"] for x in row] for row in pilot_stats], axis=0)/4
    budget = 32*costs[2]
    counts = np.ones(3, dtype=int)
    while True:
        allowed = (counts @ costs + costs <= budget) & (counts < 256)
        if not allowed.any(): break
        gain = np.where(allowed, variance/(counts*(counts+1)*costs), -1)
        counts[np.argmax(gain)] += 1
    trials = []
    for seed in range(8501, 8507):
        expected = {}
        for workers in (1, 4, 8):
            row = dict(seed=seed, workers=workers)
            for mode in (("snapshot", "separate", "direct") if seed%2
                         else ("direct", "separate", "snapshot")):
                image, stat = render(mode, seed, (32, 1, 1) if mode=="direct" else counts, workers)
                if mode in expected:
                    if not np.array_equal(image, expected[mode]):
                        raise ValueError("Worker image mismatch")
                else:
                    expected[mode] = image
                row[mode] = dict(stat, mse=float(np.mean((image-a)*(image-b))))
            if not np.array_equal(expected["snapshot"], expected["separate"]):
                raise ValueError("Snapshot mismatch")
            trials.append(row)
    timing = []
    for i in range(5):
        for workers in (1, 4, 8):
            row = dict(round=i, workers=workers)
            for mode in (("snapshot", "separate", "direct") if i%2
                         else ("direct", "separate", "snapshot")):
                _, row[mode] = render(mode, 8601, (32, 1, 1) if mode=="direct" else counts, workers)
            timing.append(row)
    results[name] = dict(counts=counts.tolist(), variance=variance.tolist(),
                         cost_ms=costs.tolist(), budget_ms=float(budget),
                         pilot_stats=pilot_stats, trials=trials, timing=timing)
    print(name, "counts", counts, "pilot wall ms",
          round(sum(x["wall_ms"] for row in pilot_stats for x in row), 2), flush=True)
    for workers in (1, 4, 8):
        rows = [r for r in timing if r["workers"]==workers]
        tests = [r for r in trials if r["workers"]==workers]
        print(workers, [(m, round(statistics.median(r[m]["wall_ms"] for r in rows), 2),
                        round(statistics.mean(r[m]["mse"] for r in tests), 6))
                       for m in ("snapshot", "separate", "direct")], flush=True)
Path("docs/measurements/depth-snapshot-workers.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")
