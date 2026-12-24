from pathlib import Path
import json
import random
import statistics
import subprocess

import numpy as np


def quantile(values, p):
    ordered = sorted(values)
    x = (len(ordered) - 1) * p
    lo, hi = int(x), min(int(x) + 1, len(ordered) - 1)
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (x - lo)


root = Path("out")
base = Path("scenes/many_lights.rt").read_text(encoding="utf-8")
side = 384
x, z = np.meshgrid(np.linspace(-3.8, 3.8, side + 1), np.linspace(3.8, -3.8, side + 1))
y = .065 * np.sin(4 * x + z) * np.cos(5 * z) + .025 * np.sin(9 * x - 3 * z)
grid = np.round(np.stack((x, y, z), axis=-1) * 2**18) / 2**18
a, b, c, d = (p.reshape(-1, 3) for p in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:]))
triangles = np.vstack((np.hstack((a, b - a, c - a)), np.hstack((d, c - d, b - d))))
scene = root / "leaf-aosoa-terrain-384.rt"
with scene.open("w", encoding="utf-8", newline="\n") as stream:
    for line in base.splitlines():
        if line.startswith("quad floor "):
            np.savetxt(stream, triangles, fmt="triangle floor " + " ".join(["%.17g"] * 9))
        else:
            stream.write(line + "\n")

pairs = []
for trial in range(30):
    widths = [4, 8, 16]
    random.Random(653921 + trial).shuffle(widths)
    modes = list("0123456")
    random.Random(77201 + trial).shuffle(modes)
    rows = {}
    for width in widths:
        row = json.loads(subprocess.check_output(
            [f"out/bvh_leaf_aosoa{width}.exe", str(scene), "".join(modes)], text=True))
        if not row["thresholds_match_core"] or not row["packet_matches_core"]:
            raise RuntimeError(f"correctness failure in width {width}, trial {trial}")
        rows[str(width)] = row
    for key in ("rays", "nodes", "leaves", "triangle_candidates", "pure_triangle_leaf_histogram"):
        if any(rows[str(width)][key] != rows["4"][key] for width in (8, 16)):
            raise RuntimeError(f"workload mismatch for {key}, trial {trial}")
    pairs.append(rows)
    print("trial", trial + 1, "of", 30, flush=True)

ratios = {f"{width}/4": [p[str(width)]["leaf_packet4_ms"] / p["4"]["leaf_packet4_ms"]
                         for p in pairs] for width in (8, 16)}
bootstrap = {}
for width, values in ratios.items():
    rng = random.Random(98113 + int(width.split("/")[0]))
    means = [statistics.mean(rng.choices(values, k=len(values))) for _ in range(50000)]
    bootstrap[width] = [quantile(means, .025), quantile(means, .975)]
result = {
    "scene": str(scene), "triangles": 2 * side * side, "process_pairs": len(pairs),
    "ratio_median": {key: statistics.median(values) for key, values in ratios.items()},
    "ratio_range": {key: [min(values), max(values)] for key, values in ratios.items()},
    "ratio_bootstrap_mean_95": bootstrap,
    "storage_bytes_median": {str(width): statistics.median(p[str(width)]["leaf_storage_bytes"] for p in pairs)
                              for width in (4, 8, 16)},
    "build_ms_median": {str(width): statistics.median(p[str(width)]["leaf_build_ms"] for p in pairs)
                         for width in (4, 8, 16)},
    "packet_ms_median": {str(width): statistics.median(p[str(width)]["leaf_packet4_ms"] for p in pairs)
                          for width in (4, 8, 16)},
    "pairs": pairs,
}
Path("docs/measurements/bvh-leaf-aosoa-large.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print("summary", {k: v for k, v in result.items() if k != "pairs"}, flush=True)
