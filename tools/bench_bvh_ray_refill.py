"""Compare fixed four-ray batches with lane refill from the input stream."""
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
        result = subprocess.check_output(["out/bvh_ray_packet_probe.exe", str(scene), "refill"], text=True)
        classes = [json.loads(line) for line in result.splitlines() if line.strip()]
        if [row["class"] for row in classes] != ["camera", "random", "finite_any_hit"]:
            raise RuntimeError(f"unexpected output for {scene_name}/{trial}: {result}")
        rows.append({"scene": scene_name, "trial": trial, "classes": classes})
        print(scene_name, trial + 1, "of", 30, flush=True)

summary = []
for scene_name in scenes:
    for kind in ("camera", "random", "finite_any_hit"):
        group = [next(x for x in row["classes"] if x["class"] == kind)
                 for row in rows if row["scene"] == scene_name]
        for method, denominator in (("refill_ms", "fixed_ms"), ("refill_ms", "bvh8_ms")):
            ratios = [x[method] / x[denominator] for x in group]
            rng = random.Random(19891 + sum(map(ord, scene_name + kind + denominator)))
            boot = sorted(statistics.mean(rng.choices(ratios, k=len(ratios))) for _ in range(50000))
            summary.append({"scene": scene_name, "class": kind,
                            "comparison": "refill_over_fixed" if denominator == "fixed_ms" else "refill_over_bvh8",
                            "process_pairs": len(group), "rays": group[0]["rays"],
                            "fixed_lane_fill_median": statistics.median(x["fixed_fill"] for x in group),
                            "refill_lane_fill_median": statistics.median(x["refill_fill"] for x in group),
                            "blocked_fraction": (group[0]["blocked"] / group[0]["rays"]
                                                 if kind == "finite_any_hit" else None),
                            "refills_per_process": statistics.median(x["refills"] for x in group),
                            "ratio_median": statistics.median(ratios),
                            "ratio_range": [min(ratios), max(ratios)],
                            "ratio_bootstrap_mean_95": [boot[int((len(boot)-1)*.025)], boot[int((len(boot)-1)*.975)]],
                            "refill_ms_median": statistics.median(x["refill_ms"] for x in group),
                            "comparison_ms_median": statistics.median(x[denominator] for x in group)})
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-refill.json").write_text(
    json.dumps({"scenes": {name: str(path) for name, path in scenes.items()},
                "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
