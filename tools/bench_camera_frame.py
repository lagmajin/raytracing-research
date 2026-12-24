"""Paired resident comparison of per-ray and per-frame camera basis work."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from reference import read_pfm

SEEDS = (61, 79, 107, 121, 149, 181, 191, 193, 197, 199)
SIZES = (64, 128)
SAMPLES = (1, 4)
REPEATS = 5
METHODS = {"base": [], "cached": ["--cache-camera-frame"]}


def run():
    root = Path("out/camera-frame")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, source in scenes().items():
        for size in SIZES:
            scene = root / f"{name}-{size}.rt"
            scene.write_text(source.replace("size 64 64", f"size {size} {size}", 1))
            for spp in SAMPLES:
                for seed in SEEDS:
                    order = list(METHODS)
                    random.Random(seed * 23 + size + spp).shuffle(order)
                    baseline = None
                    base_counts = None
                    for method in order:
                        output = root / f"{name}-{size}-{spp}-{seed}-{method}.pfm"
                        args = ["build/rt_render.exe", scene, output, str(spp), str(seed), "5",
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
                            raise AssertionError((name, size, spp, seed, method, exact, same_counts,
                                                  float(np.max(np.abs(image - baseline)))))
                        rows.append(dict(scene=name, size=size, spp=spp, seed=seed, method=method,
                                         render_ms=float(np.median(meta["resident_ms"])),
                                         samples_ms=meta["resident_ms"], camera_frame_ms=meta["camera_frame_ms"],
                                         exact_match=exact, counters_match=same_counts,
                                         primary_rays=meta["primary_rays"], bounce_rays=meta["bounce_rays"],
                                         shadow_rays=meta["shadow_rays"]))
                    (root / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
                base = {(r["scene"], r["size"], r["spp"], r["seed"]): r for r in rows if r["method"] == "base"}
                cached = [r for r in rows if r["scene"] == name and r["size"] == size and
                          r["spp"] == spp and r["method"] == "cached"]
                ratios = [base[(name, size, spp, r["seed"])]["render_ms"] / r["render_ms"] for r in cached]
                one_frame = [base[(name, size, spp, r["seed"])]["render_ms"] /
                             (r["render_ms"] + r["camera_frame_ms"]) for r in cached]
                print(name, size, spp,
                      "base ms", round(float(np.median([base[(name, size, spp, seed)]["render_ms"] for seed in SEEDS])), 3),
                      "cached ms", round(float(np.median([r["render_ms"] for r in cached])), 3),
                      "speedup", round(float(np.median(ratios)), 3),
                      "one-frame", round(float(np.median(one_frame)), 3),
                      "wins", sum(v > 1 for v in ratios), "of", len(ratios),
                      "prep us", round(float(np.median([r["camera_frame_ms"] for r in cached])) * 1000, 2), flush=True)


if __name__ == "__main__":
    run()
