"""Compare row scheduling with dynamic 16x16 and 32x32 CPU tiles."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from reference import read_pfm

COUNTS = (1, 4, 8, 14, 20)
SEEDS = (61, 79, 107)
SIZES = (64, 256)
REPEATS = 6
VARIANTS = (("row", []), ("tile16", ["--tile", "16"]), ("tile32", ["--tile", "32"]))


def run():
    root = Path("out/cpu-tiles")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, original in scenes().items():
        for size in SIZES:
            scene = root / f"{name}-{size}.rt"
            scene.write_text(original.replace("size 64 64", f"size {size} {size}", 1))
            for seed in SEEDS:
                configs = [(variant, flags, workers) for variant, flags in VARIANTS for workers in COUNTS]
                random.Random(seed * 17 + size).shuffle(configs)
                reference_image = None
                reference_stats = None
                for variant, flags, workers in configs:
                    image_path = root / f"{name}-{size}-{seed}-{variant}-{workers}.pfm"
                    args = ["build/rt_render.exe", scene, image_path, "4", str(seed), "5",
                            "--camera-strata", "--sah", "--avx2", "--compact8", "--near-auto",
                            "--workers", str(workers), "--resident", str(REPEATS), *flags]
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
                        raise AssertionError((name, size, seed, variant, workers, exact, counters_match,
                                              float(np.max(np.abs(image - reference_image)))))
                    samples = meta["resident_ms"]
                    rows.append(dict(scene=name, size=size, seed=seed, variant=variant, workers=workers,
                                     samples_ms=samples, median_ms=float(np.median(samples)),
                                     worker_setup_ms=meta["worker_setup_ms"], exact_match=exact,
                                     counters_match=counters_match, **counters))
                (root / "tiles.json").write_text(json.dumps(rows, indent=1) + "\n")
            for workers in COUNTS:
                groups = {v: [r for r in rows if r["scene"] == name and r["size"] == size and
                              r["variant"] == v and r["workers"] == workers]
                          for v, _ in VARIANTS}
                row = [r["median_ms"] for r in groups["row"]]
                for variant, _ in VARIANTS:
                    values = [r["median_ms"] for r in groups[variant]]
                    ratios = [a / b for a, b in zip(row, values)]
                    print(name, size, workers, variant,
                          "ms", round(float(np.median(values)), 3),
                          "row/variant", round(float(np.median(ratios)), 3),
                          "setup ms", round(float(np.median([r["worker_setup_ms"] for r in groups[variant]])), 3),
                          flush=True)


if __name__ == "__main__":
    run()
