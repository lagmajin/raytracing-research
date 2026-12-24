from pathlib import Path
import json
import random
import statistics
import subprocess


def quantile(values, p):
    ordered = sorted(values)
    x = (len(ordered) - 1) * p
    lo, hi = int(x), min(int(x) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (x - lo)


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
    scene = root / f"leaf-det-grid-{side}.rt"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pairs = []
    for seed in range(30):
        order = list("0123456")
        random.Random(49201 + side * 11 + seed).shuffle(order)
        args = [str(scene), "".join(order)]
        stored_cmd = ["out/bvh_leaf_packet_probe_compact.exe", *args]
        recomputed_cmd = ["out/bvh_leaf_packet_probe_nodet.exe", *args]
        commands = (stored_cmd, recomputed_cmd) if seed % 2 == 0 else (recomputed_cmd, stored_cmd)
        outputs = [json.loads(subprocess.check_output(cmd, text=True)) for cmd in commands]
        stored, recomputed = outputs if seed % 2 == 0 else outputs[::-1]
        for label, row in (("stored", stored), ("recomputed", recomputed)):
            if not row["thresholds_match_core"] or not row["packet_matches_core"]:
                raise RuntimeError(f"packet mismatch for {label} at grid {side}, seed {seed}")
        for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
            if stored[key] != recomputed[key]:
                raise RuntimeError(f"workload mismatch for {key}, grid {side}")
        pairs.append({"stored": stored, "recomputed": recomputed})
    ratios = [p["recomputed"]["leaf_packet4_ms"] / p["stored"]["leaf_packet4_ms"] for p in pairs]
    bootstrap_rng = random.Random(64300 + side)
    bootstrap = [statistics.mean(bootstrap_rng.choices(ratios, k=len(ratios))) for _ in range(50000)]
    result = {
        "side": side,
        "triangles": 2 * side * side,
        "process_pairs": len(pairs),
        "packet_ratio_recompute_over_store_median": statistics.median(ratios),
        "packet_ratio_recompute_over_store_range": [min(ratios), max(ratios)],
        "packet_ratio_bootstrap_mean_95": [quantile(bootstrap, .025), quantile(bootstrap, .975)],
        "stored_leaf_storage_bytes_median": statistics.median(p["stored"]["leaf_storage_bytes"] for p in pairs),
        "recomputed_leaf_storage_bytes_median": statistics.median(p["recomputed"]["leaf_storage_bytes"] for p in pairs),
        "stored_leaf_build_ms_median": statistics.median(p["stored"]["leaf_build_ms"] for p in pairs),
        "recomputed_leaf_build_ms_median": statistics.median(p["recomputed"]["leaf_build_ms"] for p in pairs),
        "stored_packet_ms_median": statistics.median(p["stored"]["leaf_packet4_ms"] for p in pairs),
        "recomputed_packet_ms_median": statistics.median(p["recomputed"]["leaf_packet4_ms"] for p in pairs),
        "pairs": pairs,
    }
    rows.append(result)
    print(side, "ratio", result["packet_ratio_recompute_over_store_median"],
          result["packet_ratio_bootstrap_mean_95"], "storage",
          result["stored_leaf_storage_bytes_median"], result["recomputed_leaf_storage_bytes_median"])
Path("docs/measurements/bvh-leaf-packet-det.json").write_text(
    json.dumps(rows, indent=2) + "\n", encoding="utf-8")
