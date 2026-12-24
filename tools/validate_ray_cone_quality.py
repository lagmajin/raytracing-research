"""Evaluate previously selected ray-cone candidates on independent renders."""
import argparse
import json
from pathlib import Path

import numpy as np


def validate(selection, holdout):
    def seeds(data):
        return {r["seed"] for scene in data["results"] for r in scene["rows"]}

    if seeds(selection) & seeds(holdout):
        raise ValueError("Selection and holdout seeds overlap")
    ref_a = set(range(selection.get("reference_seed", 900001),
                      selection.get("reference_seed", 900001)+4))
    ref_b = set(range(holdout.get("reference_seed", 900001),
                      holdout.get("reference_seed", 900001)+4))
    if ref_a & ref_b or (ref_a | ref_b) & (seeds(selection) | seeds(holdout)):
        raise ValueError("Reference and evaluation seeds must be independent")
    scenes = {r["scene"]: r for r in holdout["results"]}
    out = []
    rng = np.random.default_rng(51907)
    for selected in selection["results"]:
        measured = scenes[selected["scene"]]
        lookup = {(r["mode"], r["spp"], r["seed"]): r for r in measured["rows"]}
        sample_seeds = sorted({r["seed"] for r in measured["rows"]})
        draws = rng.integers(0, len(sample_seeds), size=(4000, len(sample_seeds)))
        for target, choice in selected["equal_quality"].items():
            candidate = choice["bootstrap_supported_fastest_cone_spp"]
            # When no candidate qualified, inspect the largest tested spp.
            probe = int(candidate) if candidate else max(r["spp"] for r in measured["rows"]
                                                         if r["mode"] == "cone")
            base = [lookup["fixed", int(target), s] for s in sample_seeds]
            cone = [lookup["cone", probe, s] for s in sample_seeds]
            delta = np.array([c["mse_cross"]-b["mse_cross"] for b, c in zip(base, cone)])
            out.append(dict(scene=selected["scene"], target_spp=int(target),
                selected_spp=int(candidate) if candidate else None, evaluated_spp=probe,
                mse_delta=float(delta.mean()),
                paired_bootstrap_95=np.quantile(delta[draws].mean(axis=1), [.025, .975]).tolist(),
                fixed_gpu_ms=float(np.median([r["gpu_ms"] for r in base])),
                cone_gpu_ms=float(np.median([r["gpu_ms"] for r in cone])),
                fixed_wall_ms=float(np.median([r["resident_wall_ms"] for r in base])),
                cone_wall_ms=float(np.median([r["resident_wall_ms"] for r in cone]))))
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selection", type=Path, required=True)
    p.add_argument("--holdout", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = validate(json.loads(a.selection.read_text(encoding="utf-8-sig")),
                      json.loads(a.holdout.read_text(encoding="utf-8-sig")))
    a.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
