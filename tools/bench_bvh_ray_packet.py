"""Compare binary-BVH single-ray traversal with a four-ray AVX2 traversal."""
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

scenes = {"cornell": Path("scenes/cornell.rt"), "many_lights": Path("scenes/many_lights.rt"),
          "terrain_384": large}
rows = []
for scene_name, scene in scenes.items():
    for trial in range(30):
        result = subprocess.check_output(["out/bvh_ray_packet_probe.exe", str(scene)], text=True)
        classes = [json.loads(line) for line in result.splitlines() if line.strip()]
        if [row["class"] for row in classes] != ["camera", "random"]:
            raise RuntimeError(f"unexpected probe output for {scene_name}/{trial}: {result}")
        rows.append({"scene": scene_name, "trial": trial, "classes": classes})
        print(scene_name, trial + 1, "of", 30, flush=True)

summary = []
for scene_name in scenes:
    for kind in ("camera", "random"):
        group = [next(x for x in row["classes"] if x["class"] == kind)
                 for row in rows if row["scene"] == scene_name]
        methods = {
            "packet4": ("packet4_ms", "lane_fill"),
            "direction_sort": ("direction_sort_packet_ms", "sorted_direction_fill"),
            "origin_sort": ("origin_sort_packet_ms", "sorted_origin_fill"),
            "combined_sort": ("combined_sort_packet_ms", "sorted_combined_fill"),
        }
        for name, (time_key, fill_key) in methods.items():
            binary_ratios = [x[time_key] / x["scalar_binary_ms"] for x in group]
            bvh8_ratios = [x[time_key] / x["bvh8_ms"] for x in group]
            rng = random.Random(70091 + sum(map(ord, scene_name + kind + name)))
            binary_bootstrap = sorted(statistics.mean(rng.choices(binary_ratios, k=len(binary_ratios)))
                                      for _ in range(50000))
            wide_rng = random.Random(80311 + sum(map(ord, scene_name + kind + name)))
            wide_bootstrap = sorted(statistics.mean(wide_rng.choices(bvh8_ratios, k=len(bvh8_ratios)))
                                    for _ in range(50000))
            summary.append({
                "scene": scene_name, "class": kind, "method": name, "process_pairs": len(group),
                "rays": group[0]["rays"], "node_lane_fill_median": statistics.median(x[fill_key] for x in group),
                "binary_ms_median": statistics.median(x["scalar_binary_ms"] for x in group),
                "method_ms_median": statistics.median(x[time_key] for x in group),
                "bvh8_ms_median": statistics.median(x["bvh8_ms"] for x in group),
                "ratio_method_over_binary_median": statistics.median(binary_ratios),
                "ratio_method_over_binary_range": [min(binary_ratios), max(binary_ratios)],
                "ratio_method_over_binary_bootstrap_mean_95": [binary_bootstrap[int((len(binary_bootstrap)-1)*.025)],
                                                                binary_bootstrap[int((len(binary_bootstrap)-1)*.975)]],
                "ratio_method_over_bvh8_median": statistics.median(bvh8_ratios),
                "ratio_method_over_bvh8_range": [min(bvh8_ratios), max(bvh8_ratios)],
                "ratio_method_over_bvh8_bootstrap_mean_95": [wide_bootstrap[int((len(wide_bootstrap)-1)*.025)],
                                                              wide_bootstrap[int((len(wide_bootstrap)-1)*.975)]],
                "sort_scratch_bytes": group[0]["sort_memory_bytes"] if name != "packet4" else 0,
            })
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-packet.json").write_text(
    json.dumps({"scenes": {name: str(path) for name, path in scenes.items()},
                "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
