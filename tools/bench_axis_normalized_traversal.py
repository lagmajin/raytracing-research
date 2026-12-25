"""Compare scalar binary BVH traversal with axis-normalized box traversal."""
import json
import random
import statistics
import subprocess
from pathlib import Path

scenes = {
    "cornell": Path("scenes/cornell.rt"),
    "many_lights": Path("scenes/many_lights.rt"),
    "terrain_384": Path("out/ray-packet-terrain-384.rt"),
}
samples = []
for name, scene in scenes.items():
    if not scene.exists():
        raise FileNotFoundError(scene)
    for trial in range(30):
        output = subprocess.check_output(
            ["out/bvh_ray_packet_probe.exe", str(scene), "axis-traversal"], text=True
        )
        rows = [json.loads(line) for line in output.splitlines() if line.strip()]
        if [row["class"] for row in rows] != ["camera", "random"]:
            raise RuntimeError(f"unexpected output for {name}/{trial}: {output}")
        samples.append({"scene": name, "trial": trial, "classes": rows})
        print(name, trial + 1, "of 30", flush=True)

summary = []
for name in scenes:
    for kind in ("camera", "random"):
        group = [next(row for row in x["classes"] if row["class"] == kind)
                 for x in samples if x["scene"] == name]
        ratios = [row["axis_over_binary"] for row in group]
        rng = random.Random(0xA715 + sum(map(ord, name + kind)))
        boot = sorted(statistics.median(rng.choices(ratios, k=len(ratios)))
                      for _ in range(20000))
        summary.append({
            "scene": name, "class": kind, "processes": len(group),
            "rays": group[0]["rays"],
            "axis_over_binary_median": statistics.median(ratios),
            "axis_over_binary_range": [min(ratios), max(ratios)],
            "axis_over_binary_bootstrap_median_95": [boot[499], boot[19499]],
            "binary_scalar_ms_median": statistics.median(x["binary_scalar_ms"] for x in group),
            "binary_axis_normalized_ms_median": statistics.median(x["binary_axis_normalized_ms"] for x in group),
            "bvh8_ms_median": statistics.median(x["bvh8_ms"] for x in group),
        })

result = {"method": "axis_normalized_binary_bvh_traversal", "summary": summary,
          "samples": samples}
Path("docs/measurements/axis-normalized-bvh-traversal.json").write_text(
    json.dumps(result, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(summary, indent=2), flush=True)
