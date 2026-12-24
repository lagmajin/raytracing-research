"""Resident paired comparison of sphere packet widths after disabling FMA contraction."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from reference import read_pfm

SEEDS = tuple(range(300, 320))
REPEATS = 3
BASE = ["--sah", "--avx2", "--near-auto"]
COMPACT = BASE + ["--compact8"]
METHODS = {
    "base": BASE,
    "compact": COMPACT,
    "full2": COMPACT + ["--sphere4", "full", "2"],
    "full3": COMPACT + ["--sphere4", "full", "3"],
    "full4": COMPACT + ["--sphere4", "full", "4"],
}


def run():
    root = Path("out/sphere4/widths")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, text in scenes().items():
        scene = root / f"{name}.rt"
        scene.write_text(text)
        for seed in SEEDS:
            order = list(METHODS)
            random.Random(seed).shuffle(order)
            baseline = None
            for method in order:
                output = root / "frame.pfm"
                args = ["build/rt_render.exe", scene, output, "4", str(seed), "5",
                        "--camera-strata", "--resident", str(REPEATS), *METHODS[method]]
                subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
                image = read_pfm(output)
                meta = json.loads(Path(str(output) + ".json").read_text())
                if baseline is None:
                    baseline = image.copy()
                exact = bool(np.array_equal(image, baseline))
                if not exact:
                    raise AssertionError((name, seed, method, float(np.max(np.abs(image - baseline)))))
                rows.append(dict(scene=name, seed=seed, method=method,
                                 render_ms=float(np.median(meta["resident_ms"])),
                                 samples_ms=meta["resident_ms"], exact_match=exact,
                                 box_tests=meta["box_tests"], primitive_tests=meta["primitive_tests"],
                                 sphere_candidates=meta["sphere_candidates"],
                                 sphere_packets=meta["sphere_packets"]))
        (root / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
        for method in METHODS:
            group = [r for r in rows if r["scene"] == name and r["method"] == method]
            times = [r["render_ms"] for r in group]
            ratios = [next(r["render_ms"] for r in rows if r["scene"] == name and
                           r["seed"] == sample["seed"] and r["method"] == "base") / sample["render_ms"]
                      for sample in group]
            print(name, method, "ms", round(float(np.median(times)), 3),
                  "base/method", round(float(np.median(ratios)), 3),
                  "wins", sum(r > 1 for r in ratios), "of", len(ratios), flush=True)


if __name__ == "__main__":
    run()
