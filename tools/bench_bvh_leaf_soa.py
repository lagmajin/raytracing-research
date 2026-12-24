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
    scene = root / f"leaf-soa-grid-{side}.rt"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pairs = []
    for seed in range(30):
        order = list("0123456")
        random.Random(51831 + side * 11 + seed).shuffle(order)
        args = [str(scene), "".join(order)]
        compact_cmd = ["out/bvh_leaf_packet_probe_compact.exe", *args]
        soa_cmd = ["out/bvh_leaf_soa_probe.exe", *args]
        commands = (compact_cmd, soa_cmd) if seed % 2 == 0 else (soa_cmd, compact_cmd)
        outputs = [json.loads(subprocess.check_output(cmd, text=True)) for cmd in commands]
        compact, soa = outputs if seed % 2 == 0 else outputs[::-1]
        for label, row in (("compact", compact), ("soa", soa)):
            if not row["thresholds_match_core"] or not row["packet_matches_core"]:
                raise RuntimeError(f"packet mismatch for {label} at grid {side}, seed {seed}")
        for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
            if compact[key] != soa[key]:
                raise RuntimeError(f"workload mismatch for {key}, grid {side}")
        pairs.append({"compact": compact, "global_soa": soa})
    ratios = [p["global_soa"]["leaf_packet4_ms"] / p["compact"]["leaf_packet4_ms"] for p in pairs]
    bootstrap_rng = random.Random(77400 + side)
    bootstrap = [statistics.mean(bootstrap_rng.choices(ratios, k=len(ratios))) for _ in range(50000)]
    result = {
        "side": side,
        "triangles": 2 * side * side,
        "process_pairs": len(pairs),
        "packet_ratio_soa_over_compact_median": statistics.median(ratios),
        "packet_ratio_soa_over_compact_range": [min(ratios), max(ratios)],
        "packet_ratio_bootstrap_mean_95": [quantile(bootstrap, .025), quantile(bootstrap, .975)],
        "compact_leaf_storage_bytes_median": statistics.median(p["compact"]["leaf_storage_bytes"] for p in pairs),
        "global_soa_storage_bytes_median": statistics.median(p["global_soa"]["leaf_storage_bytes"] for p in pairs),
        "compact_leaf_build_ms_median": statistics.median(p["compact"]["leaf_build_ms"] for p in pairs),
        "global_soa_build_ms_median": statistics.median(p["global_soa"]["leaf_build_ms"] for p in pairs),
        "compact_packet_ms_median": statistics.median(p["compact"]["leaf_packet4_ms"] for p in pairs),
        "global_soa_packet_ms_median": statistics.median(p["global_soa"]["leaf_packet4_ms"] for p in pairs),
        "pairs": pairs,
    }
    rows.append(result)
    print(side, "ratio", result["packet_ratio_soa_over_compact_median"],
          result["packet_ratio_bootstrap_mean_95"], "storage",
          result["compact_leaf_storage_bytes_median"], result["global_soa_storage_bytes_median"])
Path("docs/measurements/bvh-leaf-packet-soa.json").write_text(
    json.dumps(rows, indent=2) + "\n", encoding="utf-8")
