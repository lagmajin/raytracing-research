"""Paired resident sweep of Binned SAH bin counts."""
from pathlib import Path
import json
import random
import subprocess
import numpy as np
from bench_sphere4 import scenes
from make_lights import make_scene
from reference import read_pfm

SEEDS = (61, 79, 107, 121, 149, 181, 191, 193, 197, 199)
BINS = (4, 8, 16, 32)
REPEATS = 5


def run():
    inputs = dict(scenes())
    inputs["lights14"] = make_scene(14, "occluded")
    root = Path("out/sah-bins")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for name, source in inputs.items():
        scene = root / f"{name}.rt"
        scene.write_text(source.replace("size 64 64", "size 128 128", 1))
        for seed in SEEDS:
            configs = list(BINS)
            random.Random(seed).shuffle(configs)
            baseline = None
            base_stats = None
            for bins in configs:
                image_path = root / "frame.pfm"
                args = ["build/rt_render.exe", scene, image_path, "4", str(seed), "5",
                        "--camera-strata", "--sah-bins", str(bins), "--avx2", "--compact8",
                        "--near-auto", "--resident", str(REPEATS)]
                subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
                image = read_pfm(image_path)
                meta = json.loads(Path(str(image_path) + ".json").read_text())
                rays = {k: meta[k] for k in ("primary_rays", "bounce_rays", "shadow_rays")}
                if baseline is None:
                    baseline = image.copy()
                    base_stats = rays
                exact = bool(np.array_equal(image, baseline))
                counters_match = rays == base_stats
                if not exact or not counters_match:
                    raise AssertionError((name, seed, bins, exact, counters_match,
                                          float(np.max(np.abs(image - baseline)))))
                rows.append(dict(scene=name, seed=seed, bins=bins,
                                 render_ms=float(np.median(meta["resident_ms"])),
                                 resident_samples_ms=meta["resident_ms"], build_ms=meta["build_ms"],
                                 bvh_active_bytes=meta["bvh_active_bytes"],
                                 packed_count=meta["packed_count"], reserved_bytes=meta["reserved_bytes"],
                                 primary_rays=meta["primary_rays"], bounce_rays=meta["bounce_rays"],
                                 shadow_rays=meta["shadow_rays"], box_tests=meta["box_tests"],
                                 primitive_tests=meta["primitive_tests"],
                                 exact_match=exact, counters_match=counters_match))
            (root / "results.json").write_text(json.dumps(rows, indent=1) + "\n")
        for bins in BINS:
            group = [r for r in rows if r["scene"] == name and r["bins"] == bins]
            print(name, bins,
                  "render", round(float(np.median([r["render_ms"] for r in group])), 3),
                  "build", round(float(np.median([r["build_ms"] for r in group])), 3),
                  "packed", int(np.median([r["packed_count"] for r in group])),
                  "bytes", int(np.median([r["bvh_active_bytes"] for r in group])),
                  "boxes", int(np.median([r["box_tests"] for r in group])),
                  "shapes", int(np.median([r["primitive_tests"] for r in group])), flush=True)


if __name__ == "__main__":
    run()
