from pathlib import Path
import json
import math
import random
import statistics
import subprocess

root = Path("out")
room = Path("scenes/cornell.rt").read_text(encoding="utf-8")
room_lines = [line for line in room.splitlines() if not line.startswith("quad white -1 0 1")]
rows = []
for kind in ("irregular", "mixed"):
    for seed in (11, 23, 37):
        rng = random.Random(seed)
        lines = list(room_lines)
        triangle_count = 320
        for i in range(triangle_count):
            x, z = rng.uniform(-0.95, 0.95), rng.uniform(-0.95, 0.95)
            a, b = rng.uniform(0, math.tau), rng.uniform(0.025, 0.12)
            c, d = a + rng.uniform(0.7, 2.4), rng.uniform(0.025, 0.12)
            ux, uz = b * math.cos(a), b * math.sin(a)
            vx, vz = d * math.cos(c), d * math.sin(c)
            y = rng.uniform(0.015, 0.12)
            lines.append(f"triangle white {x:.17g} {y:.17g} {z:.17g} {ux:.17g} 0 {uz:.17g} {vx:.17g} 0 {vz:.17g}")
        if kind == "mixed":
            for _ in range(160):
                x, z = rng.uniform(-0.95, 0.95), rng.uniform(-0.95, 0.95)
                radius = rng.uniform(0.02, 0.085)
                lines.append(f"sphere blue {x:.17g} {rng.uniform(0.04, 0.14):.17g} {z:.17g} {radius:.17g}")
            for _ in range(160):
                x, z = rng.uniform(-0.95, 0.95), rng.uniform(-0.95, 0.95)
                a, b = rng.uniform(0.03, 0.12), rng.uniform(0.03, 0.12)
                lines.append(f"quad red {x:.17g} {rng.uniform(0.03, 0.12):.17g} {z:.17g} {a:.17g} 0 0 0 0 {b:.17g}")
        scene = root / f"leaf-{kind}-{seed}.rt"
        scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
        trials = []
        for repeat in range(30):
            order = list("0123456")
            random.Random(991 + seed * 17 + repeat).shuffle(order)
            trials.append(json.loads(subprocess.check_output(
                ["out/bvh_leaf_packet_probe.exe", str(scene), "".join(order)], text=True)))
        first = trials[0]
        stable = ("rays", "nodes", "leaves", "triangles_per_leaf_histogram", "triangle_candidates",
                  "pure_triangle_leaf_histogram", "thresholds_match_core",
                  "packet_eligible_leaves", "packet_triangle_candidates", "candidate_coverage",
                  "lane_slots", "lane_utilization", "leaf_storage_bytes",
                  "scalar_cache_matches_core", "packet_matches_core", "recipdet_matches_core")
        if any(any(row[key] != first[key] for key in stable) for row in trials[1:]):
            raise RuntimeError("probe workload/correctness changed across processes")
        medians = {key: statistics.median(row[key] for row in trials)
                   for key in ("core_ms", "leaf_scalar_ms", "leaf_packet4_ms", "leaf_packet4_recipdet_ms",
                               "leaf_packet4_min2_ms", "leaf_packet4_min3_ms", "leaf_packet4_min4_ms", "leaf_build_ms")}
        paired = [row["leaf_packet4_ms"] / row["leaf_scalar_ms"] for row in trials]
        paired_thresholds={threshold:[row[f"leaf_packet4_min{threshold}_ms"]/row["leaf_packet4_ms"] for row in trials]
                           for threshold in (2,3,4)}
        pure_hist=first["pure_triangle_leaf_histogram"]
        threshold_stats=[]
        for threshold in range(1,5):
            candidates=sum(k*pure_hist[k] for k in range(threshold,5))
            slots=sum(((k+3)//4)*4*pure_hist[k] for k in range(threshold,5))
            threshold_stats.append(dict(min_triangles=threshold,packet_candidates=candidates,
                scalar_fallback_candidates=first["triangle_candidates"]-candidates,lane_slots=slots,
                lane_utilization=(candidates/slots if slots else 0)))
        ratios={str(k):dict(median=statistics.median(v),min=min(v),max=max(v)) for k,v in paired_thresholds.items()}
        rows.append(dict(kind=kind, seed=seed, **{key: first[key] for key in stable}, medians=medians,
                         threshold_stats=threshold_stats,
                         packet_over_scalar_paired_ratio_median=statistics.median(paired),
                         packet_over_scalar_paired_ratio_range=[min(paired), max(paired)],
                         fallback_over_packet_paired_ratios=ratios, rounds=trials))
        print(kind, seed, first["packet_triangle_candidates"], "/", first["triangle_candidates"],
              "coverage", round(first["candidate_coverage"], 3), "lane", round(first["lane_utilization"], 3),
              "paired ratio", round(statistics.median(paired), 3),
              "fallback ratios", {k:round(v["median"],3) for k,v in ratios.items()}, medians)
Path("docs/measurements/bvh-leaf-packet-mixed.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
