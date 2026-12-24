"""Compare scalar fallback on the tail of cross-pixel row shadow queues."""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np

from bench_embree import draw, engines, root, seeds
from bench_embree_large import terrain


def bench(name: str, path: Path) -> None:
    folder = root / f"row-tail-{name}"
    folder.mkdir(exist_ok=True)
    stamp = folder / "input.rt"
    if stamp.exists() and stamp.read_bytes() != path.read_bytes():
        raise ValueError("scene changed")
    stamp.write_bytes(path.read_bytes())
    engines["row_exact"] = ("rt_embree", ["--embree-only", "--embree-mode", "refine", "--embree-emitters", "plane"])
    variants = {
        "row8": " --primary-packet 8 --shadow-packet 8 --shadow-row",
        "row8_lt4": " --primary-packet 8 --shadow-packet 8 --shadow-row --shadow-packet-fallback 4",
        "row8_lt8": " --primary-packet 8 --shadow-packet 8 --shadow-row --shadow-packet-fallback 8",
    }
    base = "--camera-sobol --path-sobol --light-sampling grid --guard-bvh"
    rows = []
    imgs = {}
    for seed in seeds[:6]:
        order = list(variants)
        random.Random(seed + 91).shuffle(order)
        for label in order:
            image, meta = draw(path, folder, "row_exact", base + variants[label], seed, 8, 11)
            imgs[label, seed] = image
            rows.append({"label": label, "seed": seed, "spp": 8, "ms": meta["resident_ms"],
                         "shadow_rays": meta["shadow_rays"], "shadow_packets": meta["shadow_packets"],
                         "shadow_scalar_fallback_calls": meta["shadow_scalar_fallback_calls"],
                         "shadow_scalar_fallback_rays": meta["shadow_scalar_fallback_rays"],
                         "max_abs_difference_vs_row8": float(np.max(np.abs(image - imgs["row8", seed])))
                             if ("row8", seed) in imgs else None})
        reference = imgs["row8", seed]
        for label in variants:
            np.testing.assert_array_equal(imgs[label, seed], reference)
    summary = []
    for label in variants:
        ratios = [np.median(next(r["ms"] for r in rows if r["label"] == "row8" and r["seed"] == seed)) /
                  np.median(next(r["ms"] for r in rows if r["label"] == label and r["seed"] == seed))
                  for seed in seeds[:6]]
        subset = [r for r in rows if r["label"] == label]
        summary.append({"label": label, "row8_over_method_ratio_median": float(np.median(ratios)),
                        "ratio_seed_p05_p95": [float(x) for x in np.quantile(ratios, [0.05, 0.95])],
                        "wins_vs_row8": int(sum(x > 1 for x in ratios)),
                        "median_fallback_calls": float(np.median([r["shadow_scalar_fallback_calls"] for r in subset])),
                        "median_fallback_rays": float(np.median([r["shadow_scalar_fallback_rays"] for r in subset]))})
    out = {"scene": name, "seeds": list(seeds[:6]), "resident_rounds": 11,
           "settings": "64x64, 8 spp, depth 6, single worker; primary packet8 and shadow row packet8",
           "summary": summary, "rows": rows}
    (folder / "summary.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    result_path = Path("docs/measurements/embree/shadow-row-fallback.json")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result = json.loads(result_path.read_text()) if result_path.exists() else {"scenes": {}}
    result["scenes"][name] = out
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(name, [(r["label"], round(r["row8_over_method_ratio_median"], 3),
                  r["median_fallback_rays"]) for r in summary], flush=True)


if __name__ == "__main__":
    bench("many_lights", Path("scenes/many_lights.rt"))
    bench("terrain224", terrain(224))
