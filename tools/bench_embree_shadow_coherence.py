"""Measure Embree's coherent hint for per-pixel and row shadow packets."""
from __future__ import annotations

import json
import random
from pathlib import Path

import numpy as np

from bench_embree import draw, engines, root, seeds
from bench_embree_large import terrain


def bench(name: str, path: Path) -> None:
    folder = root / f"shadow-coherence-{name}"
    folder.mkdir(exist_ok=True)
    stamp = folder / "input.rt"
    if stamp.exists() and stamp.read_bytes() != path.read_bytes():
        raise ValueError("scene changed")
    stamp.write_bytes(path.read_bytes())
    engines["exact"] = ("rt_embree", ["--embree-only", "--embree-mode", "refine", "--embree-emitters", "plane"])
    flags = {
        "pixel_incoherent": " --shadow-packet 8",
        "pixel_coherent": " --shadow-packet 8 --shadow-coherent",
        "row_incoherent": " --shadow-packet 8 --shadow-row",
        "row_coherent": " --shadow-packet 8 --shadow-row --shadow-coherent",
    }
    base = "--camera-sobol --path-sobol --light-sampling grid --guard-bvh --primary-packet 8"
    rows: list[dict] = []
    images: dict[tuple[str, int], np.ndarray] = {}
    for seed in seeds[:6]:
        order = list(flags)
        random.Random(seed + 177).shuffle(order)
        for label in order:
            image, meta = draw(path, folder, "exact", base + flags[label], seed, 8, 11)
            images[label, seed] = image
            rows.append({"label": label, "seed": seed, "ms": meta["resident_ms"],
                         "shadow_rays": meta["shadow_rays"], "shadow_packets": meta["shadow_packets"],
                         "shadow_coherent": meta["shadow_coherent"],
                         "max_abs_difference_vs_pixel_incoherent": float(np.max(np.abs(image - images["pixel_incoherent", seed])))
                             if ("pixel_incoherent", seed) in images else None})
        reference = images["pixel_incoherent", seed]
        for label in flags:
            np.testing.assert_array_equal(images[label, seed], reference)

    summary = []
    for label in flags:
        sample = [row for row in rows if row["label"] == label]
        ratios = [np.median(next(r["ms"] for r in rows if r["label"] == "pixel_incoherent" and r["seed"] == seed)) /
                  np.median(next(r["ms"] for r in rows if r["label"] == label and r["seed"] == seed))
                  for seed in seeds[:6]]
        summary.append({"label": label, "pixel_incoherent_over_method_ratio_median": float(np.median(ratios)),
                        "ratio_seed_p05_p95": [float(x) for x in np.quantile(ratios, [0.05, 0.95])],
                        "wins_vs_pixel_incoherent": int(sum(x > 1 for x in ratios)),
                        "median_shadow_packets": float(np.median([r["shadow_packets"] for r in sample]))})
    out = {"scene": name, "seeds": list(seeds[:6]), "resident_rounds": 11,
           "settings": "64x64, 8 spp, depth 6, single worker, primary packet8 and shadow packet8",
           "summary": summary, "rows": rows}
    (folder / "summary.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    result_path = Path("docs/measurements/embree/shadow-coherence.json")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result = json.loads(result_path.read_text()) if result_path.exists() else {"scenes": {}}
    result["scenes"][name] = out
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(name, [(r["label"], round(r["pixel_incoherent_over_method_ratio_median"], 3))
                 for r in summary], flush=True)


if __name__ == "__main__":
    bench("many_lights", Path("scenes/many_lights.rt"))
    bench("terrain224", terrain(224))
