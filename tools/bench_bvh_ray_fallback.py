"""Measure active-lane scalar fallback against binary and BVH8 traversal."""
from pathlib import Path
import json
import random
import statistics
import subprocess

import numpy as np

out = Path("out")
base = Path("scenes/many_lights.rt").read_text(encoding="utf-8")
side = 384
x, z = np.meshgrid(np.linspace(-3.8, 3.8, side + 1), np.linspace(3.8, -3.8, side + 1))
y = .065 * np.sin(4 * x + z) * np.cos(5 * z) + .025 * np.sin(9 * x - 3 * z)
grid = np.round(np.stack((x, y, z), axis=-1) * 2**18) / 2**18
a, b, c, d = (p.reshape(-1, 3) for p in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:]))
triangles = np.vstack((np.hstack((a, b - a, c - a)), np.hstack((d, c - d, b - d))))
large = out / "ray-packet-terrain-384.rt"
with large.open("w", encoding="utf-8", newline="\n") as stream:
    for line in base.splitlines():
        if line.startswith("quad floor "):
            np.savetxt(stream, triangles, fmt="triangle floor " + " ".join(["%.17g"] * 9))
        else:
            stream.write(line + "\n")

scenes = {"cornell": Path("scenes/cornell.rt"), "many_lights": Path("scenes/many_lights.rt"), "terrain_384": large}
rows = []
for scene_name, scene in scenes.items():
    for trial in range(30):
        result = subprocess.check_output(["out/bvh_ray_packet_probe.exe", str(scene), "fallback"], text=True)
        classes = [json.loads(line) for line in result.splitlines() if line.strip()]
        if [row["class"] for row in classes] != ["camera", "random"]:
            raise RuntimeError(f"unexpected output for {scene_name}/{trial}: {result}")
        rows.append({"scene": scene_name, "trial": trial, "classes": classes})
        print(scene_name, trial + 1, "of", 30, flush=True)

summary = []
for scene_name in scenes:
    for kind in ("camera", "random"):
        group = [next(x for x in row["classes"] if x["class"] == kind)
                 for row in rows if row["scene"] == scene_name]
        for method in ("fallback_2", "fallback_3", "fallback_4"):
            key = method + "_ms"
            ratios = [x[key] / x["binary_ms"] for x in group]
            wide = [x[key] / x["bvh8_ms"] for x in group]
            rng = random.Random(43019 + sum(map(ord, scene_name + kind + method)))
            boot = sorted(statistics.mean(rng.choices(ratios, k=len(ratios))) for _ in range(50000))
            wide_rng = random.Random(70133 + sum(map(ord, scene_name + kind + method)))
            wide_boot = sorted(statistics.mean(wide_rng.choices(wide, k=len(wide))) for _ in range(50000))
            summary.append({
                "scene": scene_name, "class": kind, "method": method, "process_pairs": len(group),
                "rays": group[0]["rays"], "method_ms_median": statistics.median(x[key] for x in group),
                "binary_ms_median": statistics.median(x["binary_ms"] for x in group),
                "bvh8_ms_median": statistics.median(x["bvh8_ms"] for x in group),
                "ratio_method_over_binary_median": statistics.median(ratios),
                "ratio_method_over_binary_range": [min(ratios), max(ratios)],
                "ratio_method_over_binary_bootstrap_mean_95": [boot[int((len(boot)-1)*.025)], boot[int((len(boot)-1)*.975)]],
                "ratio_method_over_bvh8_median": statistics.median(wide),
                "ratio_method_over_bvh8_bootstrap_mean_95": [wide_boot[int((len(wide_boot)-1)*.025)], wide_boot[int((len(wide_boot)-1)*.975)]],
                "fallback_calls_per_process": statistics.median(x[method + "_calls"] / 55 for x in group),
                "fallback_rays_per_process": statistics.median(x[method + "_rays"] / 55 for x in group),
            })
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-fallback.json").write_text(
    json.dumps({"scenes": {name: str(path) for name, path in scenes.items()},
                "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
