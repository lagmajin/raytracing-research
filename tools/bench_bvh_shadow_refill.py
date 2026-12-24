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
seeds = (123, 277, 419, 521, 613, 719)
process_pairs = 10
for scene_name, scene in scenes.items():
    for seed in seeds:
        ray_path = Path(f"out/captured-shadow-{scene_name}-{seed}.rays")
        capture = subprocess.check_output(
            [str(stream_probe), str(scene), "out/ignored-shadow-capture.json", str(seed), "2", "1", "power", "dump", str(ray_path)],
            text=True, env=env)
        count = int(capture.strip().split()[-1])
        captures[f"{scene_name}/{seed}"] = {"path": str(ray_path), "rays": count, "spp": 2, "seed": seed,
                                             "light_sampling": "power", "max_depth": 6}
        for trial in range(process_pairs):
            result = subprocess.check_output([str(packet_probe), str(scene), "shadow", str(ray_path)], text=True)
            parsed = json.loads(result)
            if parsed["class"] != "captured_shadow" or parsed["rays"] != count:
                raise RuntimeError(f"bad captured-ray result for {scene_name}/{seed}/{trial}: {result}")
            rows.append({"scene": scene_name, "seed": seed, "trial": trial, "result": parsed})
            print(scene_name, "seed", seed, trial + 1, "of", process_pairs, flush=True)

summary = []
for scene_name in scenes:
    scene_rows = [row for row in rows if row["scene"] == scene_name]
    group = [row["result"] for row in scene_rows]
    seed_groups = {seed: [row["result"] for row in scene_rows if row["seed"] == seed] for seed in seeds}
    for comparison, denominator in (("refill_over_fixed", "fixed_ms"), ("refill_over_bvh8", "bvh8_ms")):
        ratios = [x["refill_ms"] / x[denominator] for x in group]
        by_seed = {seed: [x["refill_ms"] / x[denominator] for x in seed_groups[seed]] for seed in seeds}
        seed_medians = {str(seed): statistics.median(values) for seed, values in by_seed.items()}
        rng = random.Random(31871 + sum(map(ord, scene_name + comparison)))
        boot = []
        for _ in range(50000):
            sampled_seeds = rng.choices(seeds, k=len(seeds))
            sample = []
            for seed in sampled_seeds:
                sample.extend(rng.choices(by_seed[seed], k=process_pairs))
            boot.append(statistics.mean(sample))
        boot.sort()
        summary.append({
            "scene": scene_name, "comparison": comparison, "seeds": list(seeds),
            "process_pairs_per_seed": process_pairs, "process_pairs": len(group),
            "ray_count_by_seed": {str(seed): seed_groups[seed][0]["rays"] for seed in seeds},
            "blocked_fraction": statistics.median(x["blocked"] / x["rays"] for x in group),
            "fixed_lane_fill_median": statistics.median(x["fixed_fill"] for x in group),
            "refill_lane_fill_median": statistics.median(x["refill_fill"] for x in group),
            "blocked_fraction_by_seed": {str(seed): seed_groups[seed][0]["blocked"] / seed_groups[seed][0]["rays"] for seed in seeds},
            "ratio_median_by_seed": seed_medians,
            "ratio_median": statistics.median(ratios), "ratio_range": [min(ratios), max(ratios)],
            "ratio_bootstrap_mean_95": [boot[int((len(boot)-1)*.025)], boot[int((len(boot)-1)*.975)]],
            "refill_ms_median": statistics.median(x["refill_ms"] for x in group),
            "comparison_ms_median": statistics.median(x[denominator] for x in group),
        })
print(json.dumps(summary, indent=1), flush=True)
Path("docs/measurements/bvh-ray-shadow-refill.json").write_text(
    json.dumps({"captures": captures, "seeds": list(seeds), "process_pairs_per_seed": process_pairs,
                "summary": summary, "rows": rows}, indent=2) + "\n",
    encoding="utf-8")
