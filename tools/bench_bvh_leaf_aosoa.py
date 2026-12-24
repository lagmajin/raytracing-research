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
    scene = root / f"leaf-aosoa-grid-{side}.rt"
    scene.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pairs = []
    for seed in range(30):
        widths = [4, 8, 16]
        random.Random(92731 + side * 13 + seed).shuffle(widths)
        mode_order = list("0123456")
        random.Random(28311 + side * 7 + seed).shuffle(mode_order)
        results = {}
        stable_row = None
        for width in widths:
            cmd = [f"out/bvh_leaf_aosoa{width}.exe", str(scene), "".join(mode_order)]
            row = json.loads(subprocess.check_output(cmd, text=True))
            if not row["thresholds_match_core"] or not row["packet_matches_core"]:
                raise RuntimeError(f"correctness failure in AoSoA{width} at grid {side}, seed {seed}")
            if stable_row is None:
                stable_row = row
            else:
                for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
                    if row[key] != stable_row[key]:
                        raise RuntimeError(f"workload mismatch for {key} at grid {side}")
            results[str(width)] = row
        pairs.append(results)
    ratios = {f"{width}/4": [p[str(width)]["leaf_packet4_ms"] / p["4"]["leaf_packet4_ms"]
                             for p in pairs] for width in (8, 16)}
    bootstrap = {}
    for width, values in ratios.items():
        rng = random.Random(72600 + side + int(width.split("/")[0]))
        means = [statistics.mean(rng.choices(values, k=len(values))) for _ in range(50000)]
        bootstrap[width] = [quantile(means, .025), quantile(means, .975)]
    result = {
        "side": side,
        "triangles": 2 * side * side,
        "process_pairs": len(pairs),
        "ratio_median": {k: statistics.median(v) for k, v in ratios.items()},
        "ratio_range": {k: [min(v), max(v)] for k, v in ratios.items()},
        "ratio_bootstrap_mean_95": bootstrap,
        "storage_bytes_median": {str(width): statistics.median(p[str(width)]["leaf_storage_bytes"] for p in pairs)
                                  for width in (4, 8, 16)},
        "build_ms_median": {str(width): statistics.median(p[str(width)]["leaf_build_ms"] for p in pairs)
                             for width in (4, 8, 16)},
        "packet_ms_median": {str(width): statistics.median(p[str(width)]["leaf_packet4_ms"] for p in pairs)
                              for width in (4, 8, 16)},
        "pairs": pairs,
    }
    rows.append(result)
    print(side, result["ratio_median"], result["ratio_bootstrap_mean_95"],
          "storage", result["storage_bytes_median"], flush=True)
Path("docs/measurements/bvh-leaf-aosoa.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
