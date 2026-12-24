"""Compare per-node AVX2 division with per-ray precomputed reciprocals."""
from pathlib import Path
import json
import random
import statistics
import subprocess

scenes = {"cornell": Path("scenes/cornell.rt"), "many_lights": Path("scenes/many_lights.rt"),
          "terrain_384": Path("out/ray-packet-terrain-384.rt")}
if not scenes["terrain_384"].exists():
    raise FileNotFoundError("run tools/bench_bvh_ray_packet.py once to generate the terrain scene")
rows = []
for scene_name, scene in scenes.items():
    for trial in range(30):
        result = subprocess.check_output(["out/bvh_ray_packet_probe.exe", str(scene), "inverse"], text=True)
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
        for method, denominator in (("inverse_packet_ms", "divide_packet_ms"),
                                    ("bvh8_inverse_ms", "bvh8_divide_ms")):
            ratios = [x[method] / x[denominator] for x in group]
            rng = random.Random(15161 + sum(map(ord, scene_name + kind + method)))
            boot = sorted(statistics.mean(rng.choices(ratios, k=len(ratios))) for _ in range(50000))
            summary.append({"scene": scene_name, "class": kind, "method": method,
                            "process_pairs": len(group), "rays": group[0]["rays"],
                            "ratio_inverse_over_divide_median": statistics.median(ratios),
                            "ratio_range": [min(ratios), max(ratios)],
                            "ratio_bootstrap_mean_95": [boot[int((len(boot)-1)*.025)], boot[int((len(boot)-1)*.975)]],
                            "inverse_ms_median": statistics.median(x[method] for x in group),
                            "divide_ms_median": statistics.median(x[denominator] for x in group)})
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-inverse.json").write_text(
    json.dumps({"scenes": {name: str(path) for name, path in scenes.items()},
                "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
