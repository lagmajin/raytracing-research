from pathlib import Path
import json
import math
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
for kind in ("irregular", "mixed"):
    for scene_seed in (11, 23, 37):
        rng = random.Random(scene_seed)
        lines = list(room_lines)
        for _ in range(320):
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
        scene = root / f"leaf-soa-{kind}-{scene_seed}.rt"
        scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
        pairs = []
        for trial in range(30):
            order = list("0123456")
            random.Random(88103 + scene_seed * 17 + trial).shuffle(order)
            args = [str(scene), "".join(order)]
            compact_cmd = ["out/bvh_leaf_packet_probe_compact.exe", *args]
            soa_cmd = ["out/bvh_leaf_soa_probe.exe", *args]
            commands = (compact_cmd, soa_cmd) if trial % 2 == 0 else (soa_cmd, compact_cmd)
            outputs = [json.loads(subprocess.check_output(cmd, text=True)) for cmd in commands]
            compact, soa = outputs if trial % 2 == 0 else outputs[::-1]
            for label, row in (("compact", compact), ("soa", soa)):
                if not row["thresholds_match_core"] or not row["packet_matches_core"]:
                    raise RuntimeError(f"packet mismatch for {label} in {kind}/{scene_seed}/{trial}")
            for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
                if compact[key] != soa[key]:
                    raise RuntimeError(f"workload mismatch for {key} in {kind}/{scene_seed}")
            pairs.append({"compact": compact, "global_soa": soa})
        ratios = [p["global_soa"]["leaf_packet4_ms"] / p["compact"]["leaf_packet4_ms"] for p in pairs]
        bootstrap_rng = random.Random(88500 + scene_seed + (100 if kind == "mixed" else 0))
        bootstrap = [statistics.mean(bootstrap_rng.choices(ratios, k=len(ratios))) for _ in range(50000)]
        result = {
            "kind": kind,
            "scene_seed": scene_seed,
            "process_pairs": len(pairs),
            "triangles": 320,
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
        print(kind, scene_seed, "ratio", round(result["packet_ratio_soa_over_compact_median"], 4),
              [round(v, 4) for v in result["packet_ratio_bootstrap_mean_95"]],
              "storage", result["compact_leaf_storage_bytes_median"], result["global_soa_storage_bytes_median"],
              flush=True)
Path("docs/measurements/bvh-leaf-packet-soa-mixed.json").write_text(
    json.dumps(rows, indent=2) + "\n", encoding="utf-8")
