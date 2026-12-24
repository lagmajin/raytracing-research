"""Long fixed-seed precision and cost comparison for sphere4 tangent fallback."""
from pathlib import Path
import argparse
import json
import random
import subprocess

import numpy as np
from reference import read_pfm

root = Path("out/sphere4/guard-stress")
root.mkdir(parents=True, exist_ok=True)
parser = argparse.ArgumentParser()
parser.add_argument("--scene", choices=("grid", "layers", "room"), default="layers")
parser.add_argument("--seeds", type=int, default=100)
parser.add_argument("--eps", nargs="+", type=float, default=[1e-6, 1e-4, 1e-2, 1.0])
parser.add_argument("--resident", type=int, default=5)
args = parser.parse_args()
scene = root / "layers.rt"
room = Path("scenes/cornell.rt").read_text()
empty = "\n".join(line for line in room.splitlines() if not line.startswith("sphere "))
grid = empty + "\n" + "".join(
    f"sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n"
    for i in range(30) for j in range(30))
layers = empty + "\n" + "".join(
    f"sphere blue {(x-4)*.21:.6f} {.15+y*.21:.6f} {-.88+.16*z:.6f} .077\n"
    for z in range(12) for x in range(9) for y in range(7))
scene.write_text({"grid": grid, "layers": layers, "room": room}[args.scene])

methods = {
    "base": ["--sah", "--avx2", "--near-auto"],
    "full3": ["--sah", "--avx2", "--near-auto", "--compact8", "--sphere4", "full", "3"],
    "filterguard3": ["--sah", "--avx2", "--near-auto", "--compact8", "--sphere4", "filter-guard", "3",
                     "--sphere-guard-eps", "1e-4"],
}
for eps in args.eps:
    key = f"guard3_eps{eps:g}"
    methods[key] = ["--sah", "--avx2", "--near-auto", "--compact8", "--sphere4", "guard", "3",
                    "--sphere-guard-eps", f"{eps:g}"]
rows = []
seeds = [121, *range(2000, 2000 + args.seeds)]
for index, seed in enumerate(seeds):
    images = {}
    order = list(methods)
    random.Random(seed).shuffle(order)
    for method in order:
        output = root / f"{seed}.pfm"
        subprocess.run(["build/rt_render", scene, output, "4", str(seed), "5",
                        "--camera-strata", "--resident", str(args.resident), *methods[method]], check=True,
                       stdout=subprocess.DEVNULL)
        image = read_pfm(output)
        metadata = json.loads(Path(str(output) + ".json").read_text())
        resident = metadata["resident_ms"]
        if len(resident) != args.resident:
            raise RuntimeError(f"expected {args.resident} resident samples, got {len(resident)}")
        images[method] = image.copy()
        rows.append({
            "seed": seed,
            "method": method,
            "render_ms": float(np.median(resident)),
            "resident_samples_ms": resident,
            "sphere_fallbacks": metadata["sphere_fallbacks"],
            "sphere_candidates": metadata["sphere_candidates"],
            "sphere_packets": metadata["sphere_packets"],
            "primitive_tests": metadata["primitive_tests"],
            "exact_match_to_base": None,
            "differing_components": None,
            "max_abs_diff": None,
        })
    baseline = images["base"]
    for row in rows[-len(methods):]:
        delta = np.abs(images[row["method"]] - baseline)
        row["exact_match_to_base"] = bool(np.array_equal(images[row["method"]], baseline))
        row["differing_components"] = int(np.count_nonzero(delta))
        row["max_abs_diff"] = float(delta.max(initial=0))
    if (index + 1) % 25 == 0:
        print(f"completed {index + 1}/{len(seeds)} seeds", flush=True)

path = root / "results.json"
path.write_text(json.dumps(rows, indent=1) + "\n")
for method in methods:
    if method == "base":
        continue
    selected = [row for row in rows if row["method"] == method]
    mismatches = sum(not row["exact_match_to_base"] for row in selected)
    print(method, "mismatches", mismatches,
          "max |Δ|", max(row["max_abs_diff"] for row in selected),
          "fallback median/max", float(np.median([row["sphere_fallbacks"] for row in selected])),
          "candidate median", float(np.median([row["sphere_candidates"] for row in selected])),
          max(row["sphere_fallbacks"] for row in selected),
          "render median ms", float(np.median([row["render_ms"] for row in selected])))
