from pathlib import Path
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
    for seed in range(15):
        order = list("012")
        random.Random(9841 + side * 11 + seed).shuffle(order)
        trials.append(json.loads(subprocess.check_output(
            ["out/bvh_leaf_packet_probe.exe", str(scene), "".join(order)], text=True)))
    first = trials[0]
    stable = ("rays", "nodes", "leaves", "triangles_per_leaf_histogram", "triangle_candidates",
              "packet_eligible_leaves", "lane_slots", "lane_utilization", "leaf_storage_bytes",
              "scalar_cache_matches_core", "packet_matches_core")
    if any(any(row[key] != first[key] for key in stable) for row in trials[1:]):
        raise RuntimeError("probe workload/correctness changed across runs")
    medians = {key: statistics.median(row[key] for row in trials)
               for key in ("core_ms", "leaf_scalar_ms", "leaf_packet4_ms", "leaf_build_ms")}
    paired_ratios = [row["leaf_packet4_ms"] / row["leaf_scalar_ms"] for row in trials]
    result = dict(side=side, **{key: first[key] for key in stable}, medians=medians,
                  packet_over_scalar_paired_ratio_median=statistics.median(paired_ratios),
                  packet_over_scalar_paired_ratio_range=[min(paired_ratios), max(paired_ratios)],
                  rounds=trials)
    rows.append(result)
    print(side, medians, "paired packet/scalar", statistics.median(paired_ratios),
          "range", min(paired_ratios), max(paired_ratios))
Path("docs/measurements/bvh-leaf-packet.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
