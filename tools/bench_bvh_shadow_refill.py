"""Capture actual renderer shadow rays and compare binary traversal refill."""
from pathlib import Path
import json
import os
import random
import statistics
import subprocess

scenes = {"cornell": Path("scenes/cornell.rt"), "many_lights": Path("scenes/many_lights.rt"),
          "terrain_384": Path("out/ray-packet-terrain-384.rt")}
stream_probe = Path("out/stream_sort_build/Release/rt_stream_sort.exe")
packet_probe = Path("out/bvh_ray_packet_probe.exe")
if not scenes["terrain_384"].exists():
    raise FileNotFoundError("run tools/bench_bvh_ray_packet.py once to generate the terrain scene")
if not stream_probe.exists() or not packet_probe.exists():
    raise FileNotFoundError("build stream_sort/rt_stream_sort and bvh_ray_packet_probe first")

env = os.environ.copy()
embree_bin = str(Path("out/embree450/bin").resolve())
env["PATH"] = embree_bin + os.pathsep + env.get("PATH", "")
rows = []
captures = {}
for scene_name, scene in scenes.items():
    ray_path = Path(f"out/captured-shadow-{scene_name}.rays")
    capture = subprocess.check_output(
        [str(stream_probe), str(scene), "out/ignored-shadow-capture.json", "123", "2", "1", "power", "dump", str(ray_path)],
        text=True, env=env)
    count = int(capture.strip().split()[-1])
    captures[scene_name] = {"path": str(ray_path), "rays": count, "spp": 2, "seed": 123,
                            "light_sampling": "power", "max_depth": 6}
    for trial in range(30):
        result = subprocess.check_output([str(packet_probe), str(scene), "shadow", str(ray_path)], text=True)
        parsed = json.loads(result)
        if parsed["class"] != "captured_shadow" or parsed["rays"] != count:
            raise RuntimeError(f"bad captured-ray result for {scene_name}/{trial}: {result}")
        rows.append({"scene": scene_name, "trial": trial, "result": parsed})
        print(scene_name, trial + 1, "of", 30, flush=True)

summary = []
for scene_name in scenes:
    group = [row["result"] for row in rows if row["scene"] == scene_name]
    for comparison, denominator in (("refill_over_fixed", "fixed_ms"), ("refill_over_bvh8", "bvh8_ms")):
        ratios = [x["refill_ms"] / x[denominator] for x in group]
        rng = random.Random(31871 + sum(map(ord, scene_name + comparison)))
        boot = sorted(statistics.mean(rng.choices(ratios, k=len(ratios))) for _ in range(50000))
        summary.append({
            "scene": scene_name, "comparison": comparison, "process_pairs": len(group),
            "rays": group[0]["rays"], "blocked_fraction": group[0]["blocked"] / group[0]["rays"],
            "fixed_lane_fill_median": statistics.median(x["fixed_fill"] for x in group),
            "refill_lane_fill_median": statistics.median(x["refill_fill"] for x in group),
            "ratio_median": statistics.median(ratios), "ratio_range": [min(ratios), max(ratios)],
            "ratio_bootstrap_mean_95": [boot[int((len(boot)-1)*.025)], boot[int((len(boot)-1)*.975)]],
            "refill_ms_median": statistics.median(x["refill_ms"] for x in group),
            "comparison_ms_median": statistics.median(x[denominator] for x in group),
        })
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-shadow-refill.json").write_text(
    json.dumps({"captures": captures, "process_pairs": 30, "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
