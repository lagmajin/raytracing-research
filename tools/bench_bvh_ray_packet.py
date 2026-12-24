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
        ratios = [row["ratio_packet_over_scalar"] for row in group]
        wide_ratios = [row["ratio_packet_over_bvh8"] for row in group]
        rng = random.Random(70091 + sum(map(ord, scene_name)) + (1 if kind == "random" else 0))
        bootstrap = [statistics.mean(rng.choices(ratios, k=len(ratios))) for _ in range(50000)]
        ordered = sorted(bootstrap)
        wide_rng = random.Random(80311 + sum(map(ord, scene_name)) + (1 if kind == "random" else 0))
        wide_bootstrap = sorted(statistics.mean(wide_rng.choices(wide_ratios, k=len(wide_ratios)))
                                for _ in range(50000))
        summary.append({
            "scene": scene_name, "class": kind, "process_pairs": len(group),
            "rays": group[0]["rays"], "node_lane_fill_median": statistics.median(x["lane_fill"] for x in group),
            "node_ray_lanes_median": statistics.median(x["node_ray_lanes"] for x in group),
            "scalar_binary_ms_median": statistics.median(x["scalar_binary_ms"] for x in group),
            "packet4_ms_median": statistics.median(x["packet4_ms"] for x in group),
            "bvh8_ms_median": statistics.median(x["bvh8_ms"] for x in group),
            "ratio_packet_over_scalar_median": statistics.median(ratios),
            "ratio_packet_over_scalar_range": [min(ratios), max(ratios)],
            "ratio_bootstrap_mean_95": [ordered[int((len(ordered)-1)*.025)], ordered[int((len(ordered)-1)*.975)]],
            "ratio_packet_over_bvh8_median": statistics.median(wide_ratios),
            "ratio_packet_over_bvh8_range": [min(wide_ratios), max(wide_ratios)],
            "ratio_packet_over_bvh8_bootstrap_mean_95": [wide_bootstrap[int((len(wide_bootstrap)-1)*.025)],
                                                          wide_bootstrap[int((len(wide_bootstrap)-1)*.975)]],
        })
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-packet.json").write_text(
    json.dumps({"scenes": {name: str(path) for name, path in scenes.items()},
                "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
