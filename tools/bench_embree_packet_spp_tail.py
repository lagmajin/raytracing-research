"""Measure ray-packet lane fill and render time when per-pixel spp has tails."""
from pathlib import Path
import json
import random
import statistics

import numpy as np

from bench_embree import base, draw, engines, root, seeds


engines["plane"] = ("rt_embree", ["--embree-emitters", "plane"])
scene = Path("scenes/many_lights.rt")
output = root / "packet-spp-tail"
output.mkdir(parents=True, exist_ok=True)
methods = {
    "plane": "",
    "primary4": " --primary-packet 4",
    "primary8": " --primary-packet 8",
    "shadow4": " --shadow-packet 4",
    "shadow8": " --shadow-packet 8",
    "shadow8_lt4": " --shadow-packet 8 --shadow-packet-fallback 4",
    "shadow8_lt8": " --shadow-packet 8 --shadow-packet-fallback 8",
}
rows = []
for spp in (5, 8, 9):
    folder = output / f"spp-{spp}"
    folder.mkdir(exist_ok=True)
    for seed in seeds[:6]:
        order = list(methods)
        random.Random(77123 + spp * 17 + seed).shuffle(order)
        records = {}
        reference = None
        for label in order:
            image, meta = draw(scene, folder, "plane", base + methods[label], seed, spp, 7, depth=6)
            if label == "plane":
                reference = image
            diff = np.abs(image - reference) if reference is not None else None
            primary_slots = meta.get("primary_packets", 0) * meta.get("primary_width", 0)
            packet_shadow_rays = meta.get("shadow_rays", 0) - meta.get("shadow_scalar_fallback_rays", 0)
            shadow_slots = meta.get("shadow_packets", 0) * meta.get("shadow_width", 0)
            records[label] = {
                "resident_ms": meta["resident_ms"],
                "primary_rays": meta["primary_rays"], "primary_packets": meta.get("primary_packets", 0),
                "primary_width": meta.get("primary_width", 0), "primary_slots": primary_slots,
                "primary_fill": meta["primary_rays"] / primary_slots if primary_slots else None,
                "bounce_rays": meta["bounce_rays"], "shadow_rays": meta["shadow_rays"],
                "shadow_packets": meta.get("shadow_packets", 0), "shadow_width": meta.get("shadow_width", 0),
                "shadow_packet_rays": packet_shadow_rays, "shadow_packet_slots": shadow_slots,
                "shadow_packet_fill": packet_shadow_rays / shadow_slots if shadow_slots else None,
                "shadow_scalar_fallback_calls": meta.get("shadow_scalar_fallback_calls", 0),
                "shadow_scalar_fallback_rays": meta.get("shadow_scalar_fallback_rays", 0),
                "max_abs_image_diff_vs_plane": float(diff.max()) if diff is not None else 0.0,
                "changed_pixels_vs_plane": int((diff.max(axis=2) > 1e-5).sum()) if diff is not None else 0,
            }
            if reference is None:
                reference = image
                records[label]["max_abs_image_diff_vs_plane"] = 0.0
                records[label]["changed_pixels_vs_plane"] = 0
        rows.append({"spp": spp, "seed": seed, "order": order, "methods": records})
        print("spp", spp, "seed", seed, "done", flush=True)

summary = []
for spp in (5, 8, 9):
    group = [row for row in rows if row["spp"] == spp]
    ratios = {}
    for label in methods:
        if label == "plane":
            continue
        values = [statistics.median(row["methods"]["plane"]["resident_ms"]) /
                  statistics.median(row["methods"][label]["resident_ms"]) for row in group]
        rng = random.Random(8143 + spp + sum(map(ord, label)))
        bootstrap = [statistics.mean(rng.choices(values, k=len(values))) for _ in range(50000)]
        ratios[label] = {
            "median": statistics.median(values), "range": [min(values), max(values)],
            "bootstrap_mean_95": [float(np.quantile(bootstrap, .025)), float(np.quantile(bootstrap, .975))],
        }
    summary.append({"spp": spp, "ratios_scalar_over_method": ratios,
                    "median_primary_fill": {label: statistics.median(row["methods"][label]["primary_fill"]
                                               for row in group if row["methods"][label]["primary_fill"] is not None)
                                             for label in ("primary4", "primary8")},
                    "median_shadow_packet_fill": {label: statistics.median(row["methods"][label]["shadow_packet_fill"]
                                                     for row in group if row["methods"][label]["shadow_packet_fill"] is not None)
                                                   for label in ("shadow4", "shadow8", "shadow8_lt4", "shadow8_lt8")},
                    "median_shadow_scalar_fallback_rays": {label: statistics.median(row["methods"][label]["shadow_scalar_fallback_rays"]
                                                            for row in group)
                                                          for label in ("shadow8_lt4", "shadow8_lt8")}})
result = {"scene": str(scene), "seeds": list(seeds[:6]), "resident_rounds": 7,
          "methods": methods, "summary": summary, "rows": rows}
Path("docs/measurements/embree/packet-spp-tail.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print("summary", json.dumps(summary, indent=1), flush=True)
