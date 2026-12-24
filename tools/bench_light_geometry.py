"""Paired test of cached area-light geometry for next-event estimation."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from bench_faces import mesh
from reference import read_pfm

SEEDS = (61, 79, 107, 121, 149, 181, 191, 193, 197, 199)
SIZES = (64, 128)
REPEATS = 5
METHODS = {"base": [], "cached": ["--cache-light-geometry"]}


def run():
    inputs = {"room": scenes()["room"], "grid": scenes()["grid"],
              "layers": scenes()["layers"], "lights36": Path("scenes/many_lights.rt").read_text(),
              "mesh512": mesh()}
    root = Path("out/light-geometry")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, source in inputs.items():
        for size in SIZES:
            scene = root / f"{name}-{size}.rt"
            scene.write_text(source.replace("size 64 64", f"size {size} {size}", 1))
            for seed in SEEDS:
                order = list(METHODS)
                random.Random(seed * 19 + size).shuffle(order)
                baseline = None
                base_counts = None
                for method in order:
                    output = root / f"{name}-{size}-{seed}-{method}.pfm"
                    args = ["build/rt_render.exe", scene, output, "4", str(seed), "5",
                            "--camera-strata", "--sah", "--avx2", "--compact8", "--near-auto",
                            "--resident", str(REPEATS), *METHODS[method]]
                    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
                    image = read_pfm(output)
                    meta = json.loads(Path(str(output) + ".json").read_text())
                    counts = {k: meta[k] for k in ("primary_rays", "bounce_rays", "shadow_rays",
                                                     "box_tests", "primitive_tests")}
                    if baseline is None:
                        baseline = image.copy()
                        base_counts = counts
                    exact = bool(np.array_equal(image, baseline))
                    same_counts = counts == base_counts
                    if not exact or not same_counts:
                        raise AssertionError((name, size, seed, method, exact, same_counts,
                                              float(np.max(np.abs(image - baseline)))))
                    rows.append(dict(scene=name, size=size, seed=seed, method=method,
                                     render_ms=float(np.median(meta["resident_ms"])),
                                     samples_ms=meta["resident_ms"], build_ms=meta["build_ms"],
                                     light_geometry_bytes=meta["light_geometry_bytes"],
                                     shadow_rays=meta["shadow_rays"], bounce_rays=meta["bounce_rays"],
                                     light_weight_evaluations=meta["light_weight_evaluations"],
                                     exact_match=exact, counters_match=same_counts))
                (root / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
            base = {(r["scene"], r["size"], r["seed"]): r for r in rows if r["method"] == "base"}
            cached = [r for r in rows if r["scene"] == name and r["size"] == size and r["method"] == "cached"]
            ratios = [base[(name, size, r["seed"])]["render_ms"] / r["render_ms"] for r in cached]
            print(name, size, "base ms", round(float(np.median([base[(name, size, s)]["render_ms"] for s in SEEDS])), 3),
                  "cached ms", round(float(np.median([r["render_ms"] for r in cached])), 3),
                  "speedup", round(float(np.median(ratios)), 3), "wins", sum(v > 1 for v in ratios), "of", len(ratios),
                  "bytes", int(np.median([r["light_geometry_bytes"] for r in cached])), flush=True)


if __name__ == "__main__":
    run()
