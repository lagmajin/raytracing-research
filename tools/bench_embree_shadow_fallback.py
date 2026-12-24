"""Compare partial Embree shadow packets with scalar fallbacks in full renders."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

root = Path("out/embree")
seeds = (12101, 12203, 12301, 12409, 12511, 12613)
METHODS = {
    "bvh8": ("bvh8", "", 8), "plane": ("plane", "", 8),
    "packet4": ("plane", " --shadow-packet 4", 8),
    "packet4_scalar_tail": ("plane", " --shadow-packet 4 --shadow-packet-fallback 4", 8),
    "packet8": ("plane", " --shadow-packet 8", 8),
    "packet8_scalar_lt4": ("plane", " --shadow-packet 8 --shadow-packet-fallback 4", 8),
    "packet8_scalar_lt8": ("plane", " --shadow-packet 8 --shadow-packet-fallback 8", 8),
}


def summarize(name: str) -> None:
    folder = root / f"shadow-tail-{name}"
    folder.mkdir(exist_ok=True)
    trials = seeds[:6]
    rows = json.loads((folder / "rows.json").read_text())
    lookup = {(row["label"], row["seed"]): row for row in rows}
    summary = []
    for label in METHODS:
        paired = [np.median(lookup[("plane", seed)]["ms"]) /
                  np.median(lookup[(label, seed)]["ms"]) for seed in trials]
        shadow = [lookup[(label, seed)] for seed in trials]
        image_diffs = []
        for seed in trials:
            image = np.load(folder / f"{label}-{seed}.npy")
            plane_image = np.load(folder / f"plane-{seed}.npy")
            image_diffs.append(np.abs(image - plane_image))
        max_diff = max(float(np.max(delta)) for delta in image_diffs)
        changed_pixels = max(int(np.count_nonzero(delta.max(axis=2) > 1e-5))
                             for delta in image_diffs)
        summary.append({
            "label": label,
            "plane_over_method_speed_ratio_median": float(np.median(paired)),
            "plane_over_method_speed_ratio_seed_p05_p95": [float(x) for x in np.quantile(paired, [0.05, 0.95])],
            "method_wins_vs_plane": int(sum(value > 1 for value in paired)),
            "median_shadow_slots": float(np.median([row.get("shadow_slots", 0) for row in shadow])),
            "median_scalar_fallback_calls": float(np.median([row.get("shadow_scalar_fallback_calls", 0) for row in shadow])),
            "median_scalar_fallback_rays": float(np.median([row.get("shadow_scalar_fallback_rays", 0) for row in shadow])),
            "max_abs_image_difference_vs_plane": max_diff,
            "max_changed_pixels_vs_plane": changed_pixels,
        })
    fallback_pairs = []
    for base_label, fallback_label in (("packet4", "packet4_scalar_tail"),
                                       ("packet8", "packet8_scalar_lt4"),
                                       ("packet8", "packet8_scalar_lt8")):
        ratios = [np.median(lookup[(base_label, seed)]["ms"]) /
                  np.median(lookup[(fallback_label, seed)]["ms"]) for seed in trials]
        fallback_pairs.append({
            "base": base_label,
            "fallback": fallback_label,
            "base_over_fallback_time_ratio_median": float(np.median(ratios)),
            "ratio_seed_p05_p95": [float(x) for x in np.quantile(ratios, [0.05, 0.95])],
            "fallback_wins": int(sum(value > 1 for value in ratios)),
        })
    out = {"scene": name, "seeds": list(trials), "resident_rounds": 11,
           "methods": list(METHODS), "summary": summary, "fallback_pairs": fallback_pairs,
           "rows": rows}
    (folder / "summary.json").write_text(json.dumps(out, indent=2) + "\n")
    result_path = Path("docs/measurements/embree/shadow-packet-fallback.json")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result = json.loads(result_path.read_text()) if result_path.exists() else {"scenes": {}}
    result["scenes"][name] = out
    result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(name, [(row["label"], round(row["plane_over_method_speed_ratio_median"], 3),
                  row["median_scalar_fallback_rays"], row["max_abs_image_difference_vs_plane"])
                 for row in summary], flush=True)


if __name__ == "__main__":
    for scene in ("many_lights", "layers", "grid", "mesh"):
        summarize(scene)
