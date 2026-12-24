"""Resident dynamic row scheduler scaling for the CPU renderer."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from reference import read_pfm

COUNTS = (1, 2, 4, 8, 14, 20)
SEEDS = (61, 79, 107)
SIZES = (64, 256)
REPEATS = 6


def run():
    root = Path("out/cpu-workers")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, original in scenes().items():
        for size in SIZES:
            scene = root / f"{name}-{size}.rt"
            scene.write_text(original.replace("size 64 64", f"size {size} {size}", 1))
            for seed in SEEDS:
                order = list(COUNTS)
                random.Random(seed * 13 + size).shuffle(order)
                reference_image = None
                reference_stats = None
                for workers in order:
                    image_path = root / f"{name}-{size}-{seed}-{workers}.pfm"
                    args = ["build/rt_render.exe", scene, image_path, "4", str(seed), "5",
                            "--camera-strata", "--sah", "--avx2", "--compact8", "--near-auto",
                            "--workers", str(workers), "--resident", str(REPEATS)]
                    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
                    image = read_pfm(image_path)
                    meta = json.loads(Path(str(image_path) + ".json").read_text())
                    counters = {k: meta[k] for k in ("primary_rays", "bounce_rays", "shadow_rays",
                                                       "box_tests", "primitive_tests")}
                    if reference_image is None:
                        reference_image, reference_stats = image, counters
                    exact = bool(np.array_equal(image, reference_image))
                    counters_match = counters == reference_stats
                    if not exact or not counters_match:
                        raise AssertionError((name, size, seed, workers, exact, counters_match,
                                              float(np.max(np.abs(image - reference_image)))))
                    samples = meta["resident_ms"]
                    rows.append(dict(scene=name, size=size, seed=seed, workers=workers,
                                     samples_ms=samples, median_ms=float(np.median(samples)),
                                     worker_setup_ms=meta["worker_setup_ms"],
                                     render_ms=meta["render_ms"], exact_match=exact,
                                     counters_match=counters_match, **counters))
                (root / "workers.json").write_text(json.dumps(rows, indent=1) + "\n")
            for workers in COUNTS:
                group = [r for r in rows if r["scene"] == name and r["size"] == size and r["workers"] == workers]
                times = [r["median_ms"] for r in group]
                base = [r["median_ms"] for r in rows if r["scene"] == name and r["size"] == size and r["workers"] == 1]
                ratios = [b / t for b, t in zip(base, times)]
                print(name, size, workers, "ms", round(float(np.median(times)), 3),
                      "speedup", round(float(np.median(ratios)), 3),
                      "setup ms", round(float(np.median([r["worker_setup_ms"] for r in group])), 3), flush=True)


if __name__ == "__main__":
    run()
