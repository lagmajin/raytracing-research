import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time

import numpy as np
from reference import read_pfm, read_scene, mitsuba_scene

root = Path("out/depth-snapshot")
root.mkdir(parents=True, exist_ok=True)
exe = os.environ.get("DEPTH_SNAPSHOT_EXE", "build-x64/rt_depth_snapshot_probe.exe")
results = {}
for name, counts in (("cornell", (60, 5, 1)), ("rough", (49, 7, 3))):
    folder = root/name
    folder.mkdir(exist_ok=True)
    text = (Path("scenes")/(name+".rt")).read_text(encoding="utf-8-sig")
    text = re.sub(r"(?m)^size\s+\d+\s+\d+", "size 64 64", text, count=1)
    text = text.replace("ggxauto ", "ggx ")
    scene = folder/"scene.rt"
    if scene.exists() and scene.read_text(encoding="utf-8") != text:
        raise ValueError("Scene changed; use a fresh output directory")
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
    def render(mode, seed, ns):
        path = folder/"frame.pfm"
        start = time.perf_counter()
        raw = subprocess.check_output([exe, str(scene), str(path), mode, str(seed),
                                       *map(str, ns)], text=True)
        image = read_pfm(path).astype(float)
        wall = (time.perf_counter()-start)*1000
        return image, dict(json.loads(raw), wall_ms=wall)
    render("verify", 7401, (2, 2, 2))
    trials = []
    for i in range(6):
        seed = 7501+i
        images, row = {}, dict(seed=seed)
        order = ("snapshot", "separate", "direct")
        if i%2: order = tuple(reversed(order))
        for mode in order:
            image, stats = render(mode, seed, (32, 1, 1) if mode == "direct" else counts)
            images[mode] = image
            row[mode] = dict(stats, mse=float(np.mean((image-a)*(image-b))))
        if not np.array_equal(images["snapshot"], images["separate"]):
            raise ValueError("Snapshot image differs from separately traced levels")
        trials.append(row)
    # Fixed seed and alternating order for wall-time repetitions.
    timing = []
    for i in range(7):
        row = {}
        for mode in (("snapshot", "separate", "direct") if i%2 == 0
                     else ("direct", "separate", "snapshot")):
            _, row[mode] = render(mode, 7601, (32, 1, 1) if mode == "direct" else counts)
        timing.append(row)
    results[name] = dict(counts=counts, trials=trials, timing=timing)
    print(name, "MSE", [(m, round(statistics.mean(t[m]["mse"] for t in trials), 6))
                         for m in ("snapshot", "separate", "direct")], "wall ms",
          [(m, round(statistics.median(t[m]["wall_ms"] for t in timing), 2))
           for m in ("snapshot", "separate", "direct")], flush=True)
Path("docs/measurements/depth-snapshot.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")
