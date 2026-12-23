"""Measure full, quantized and brute-force CPU BVHs with paired rays."""
import argparse
import json
from pathlib import Path
import random
import statistics
import subprocess

import numpy as np
from reference import read_pfm

p = argparse.ArgumentParser()
p.add_argument("scene")
p.add_argument("--exe", default="build/rt_render.exe")
p.add_argument("--spp", type=int, default=32)
p.add_argument("--repeats", type=int, default=5)
p.add_argument("--out", default="out/bvh")
args = p.parse_args()
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
configs = {"full": [], "quantized": ["--quantized-bvh"], "brute": ["--brute"]}
rows = {name: [] for name in configs}
schedule = random.Random(7)
for rep in range(args.repeats):
    order = list(configs)
    schedule.shuffle(order)
    images = {}
    for name in order:
        path = out / f"{name}_{rep}.pfm"
        subprocess.run([args.exe, args.scene, str(path), str(args.spp), str(100+rep), "6",
                        *configs[name]], check=True, stdout=subprocess.DEVNULL)
        rows[name].append(json.loads(Path(str(path)+".json").read_text()))
        images[name] = read_pfm(path)
    for name in order:
        np.testing.assert_allclose(images[name], images["full"], rtol=0, atol=2e-6)
report = {"scene": args.scene, "spp": args.spp, "runs": rows}
(out / "report.json").write_text(json.dumps(report, indent=2))
for name, values in rows.items():
    print(name, "median_render_ms", round(statistics.median(x["render_ms"] for x in values), 3),
          "active_bytes", values[0]["bvh_active_bytes"], "boxes", values[0]["box_tests"],
          "primitives", values[0]["primitive_tests"])
