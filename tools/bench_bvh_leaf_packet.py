from pathlib import Path

def quantile(values, p):
    ordered = sorted(values)
    x = (len(ordered)-1)*p
    lo, hi = int(x), min(int(x)+1, len(ordered)-1)
    return ordered[lo] + (ordered[hi]-ordered[lo])*(x-lo)
import json
import random
import statistics
import subprocess

root = Path("out")
room = Path("scenes/cornell.rt").read_text(encoding="utf-8")
room_lines = [line for line in room.splitlines() if not line.startswith("quad white -1 0 1")]
rows = []
for side in (16, 32, 64, 128):
    lines = list(room_lines)
    step = 2.0 / side
    for i in range(side):
        for j in range(side):
            x, z = -1 + i * step, -1 + j * step
            lines.append(f"triangle white {x:.17g} 0 {z+step:.17g} {step:.17g} 0 0 0 0 {-step:.17g}")
            lines.append(f"triangle white {x+step:.17g} 0 {z:.17g} {-step:.17g} 0 0 0 0 {step:.17g}")
    scene = root / f"leaf-grid-{side}.rt"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    trials = []
    for seed in range(30):
        order = list("0123456")
        random.Random(9841 + side * 11 + seed).shuffle(order)
        trials.append(json.loads(subprocess.check_output(
            ["out/bvh_leaf_packet_probe.exe", str(scene), "".join(order)], text=True)))
    first = trials[0]
    stable = ("rays", "nodes", "leaves", "triangles_per_leaf_histogram", "triangle_candidates",
              "pure_triangle_leaf_histogram", "thresholds_match_core",
              "packet_eligible_leaves", "lane_slots", "lane_utilization", "leaf_storage_bytes",
              "scalar_cache_matches_core", "packet_matches_core", "recipdet_matches_core")
    if any(any(row[key] != first[key] for key in stable) for row in trials[1:]):
        raise RuntimeError("probe workload/correctness changed across runs")
    medians = {key: statistics.median(row[key] for row in trials)
               for key in ("core_ms", "leaf_scalar_ms", "leaf_packet4_ms", "leaf_packet4_recipdet_ms",
                           "leaf_packet4_min2_ms", "leaf_packet4_min3_ms", "leaf_packet4_min4_ms", "leaf_build_ms")}
    paired_ratios = [row["leaf_packet4_ms"] / row["leaf_scalar_ms"] for row in trials]
    paired_recipdet_ratios = [row["leaf_packet4_recipdet_ms"] / row["leaf_packet4_ms"] for row in trials]
    bootstrap_rng = random.Random(7400 + side)
    bootstrap_means = [statistics.mean(bootstrap_rng.choices(paired_recipdet_ratios, k=len(paired_recipdet_ratios)))
                       for _ in range(50000)]
    result = dict(side=side, **{key: first[key] for key in stable}, medians=medians,
                  packet_over_scalar_paired_ratio_median=statistics.median(paired_ratios),
                  packet_over_scalar_paired_ratio_range=[min(paired_ratios), max(paired_ratios)],
                  recipdet_over_packet_paired_ratio_median=statistics.median(paired_recipdet_ratios),
                  recipdet_over_packet_paired_ratio_range=[min(paired_recipdet_ratios), max(paired_recipdet_ratios)],
                  recipdet_over_packet_paired_bootstrap_95=[quantile(bootstrap_means,.025),quantile(bootstrap_means,.975)],
                  rounds=trials)
    pure_hist=first["pure_triangle_leaf_histogram"]
    result["threshold_stats"]=[]
    for threshold in range(1,5):
        candidates=sum(k*pure_hist[k] for k in range(threshold,5))
        slots=sum(((k+3)//4)*4*pure_hist[k] for k in range(threshold,5))
        result["threshold_stats"].append(dict(min_triangles=threshold,
            packet_candidates=candidates,scalar_fallback_candidates=first["triangle_candidates"]-candidates,
            lane_slots=slots,lane_utilization=(candidates/slots if slots else 0)))
    rows.append(result)
    print(side, medians, "paired packet/scalar", statistics.median(paired_ratios),
          "range", min(paired_ratios), max(paired_ratios),
          "recipdet/packet", statistics.median(paired_recipdet_ratios),
          "range", min(paired_recipdet_ratios), max(paired_recipdet_ratios),
          "bootstrap95", result["recipdet_over_packet_paired_bootstrap_95"])
Path("docs/measurements/bvh-leaf-packet.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
