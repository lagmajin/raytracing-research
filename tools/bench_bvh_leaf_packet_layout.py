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
    scene = root / f"leaf-layout-grid-{side}.rt"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pairs = []
    for seed in range(30):
        order = list("0123456")
        random.Random(38921 + side * 11 + seed).shuffle(order)
        args = [str(scene), "".join(order)]
        full_cmd = ["out/bvh_leaf_packet_probe_full.exe", *args]
        compact_cmd = ["out/bvh_leaf_packet_probe_compact.exe", *args]
        commands = (full_cmd, compact_cmd) if seed % 2 == 0 else (compact_cmd, full_cmd)
        outputs = [json.loads(subprocess.check_output(cmd, text=True)) for cmd in commands]
        full, compact = outputs if seed % 2 == 0 else outputs[::-1]
        for row in (full, compact):
            if not row["thresholds_match_core"] or not row["packet_matches_core"]:
                raise RuntimeError(f"packet mismatch at grid {side}, seed {seed}")
        for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
            if full[key] != compact[key]:
                raise RuntimeError(f"workload mismatch for {key}, grid {side}")
        pairs.append({"full": full, "compact": compact})
    ratios = [p["compact"]["leaf_packet4_ms"] / p["full"]["leaf_packet4_ms"] for p in pairs]
    bootstrap_rng = random.Random(57100 + side)
    bootstrap = [statistics.mean(bootstrap_rng.choices(ratios, k=len(ratios))) for _ in range(50000)]
    result = {
        "side": side,
        "triangles": 2 * side * side,
        "process_pairs": len(pairs),
        "packet_ratio_compact_over_full_median": statistics.median(ratios),
        "packet_ratio_compact_over_full_range": [min(ratios), max(ratios)],
        "packet_ratio_bootstrap_mean_95": [quantile(bootstrap, .025), quantile(bootstrap, .975)],
        "full_leaf_storage_bytes_median": statistics.median(p["full"]["leaf_storage_bytes"] for p in pairs),
        "compact_leaf_storage_bytes_median": statistics.median(p["compact"]["leaf_storage_bytes"] for p in pairs),
        "full_leaf_build_ms_median": statistics.median(p["full"]["leaf_build_ms"] for p in pairs),
        "compact_leaf_build_ms_median": statistics.median(p["compact"]["leaf_build_ms"] for p in pairs),
        "full_packet_ms_median": statistics.median(p["full"]["leaf_packet4_ms"] for p in pairs),
        "compact_packet_ms_median": statistics.median(p["compact"]["leaf_packet4_ms"] for p in pairs),
        "pairs": pairs,
    }
    rows.append(result)
    print(side, "ratio", result["packet_ratio_compact_over_full_median"],
          result["packet_ratio_bootstrap_mean_95"], "storage",
          result["full_leaf_storage_bytes_median"], result["compact_leaf_storage_bytes_median"])
Path("docs/measurements/bvh-leaf-packet-layout.json").write_text(
    json.dumps(rows, indent=2) + "\n", encoding="utf-8")
