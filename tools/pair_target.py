"""Held-out paired comparisons against a fresh 32 spp baseline."""
import json
import random
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from reference import read_pfm

plans = {"cornell": [32, 40, 12, 16, 12], "fog": [32, 36, 36, 36, 36]}
modes = ["base", "shadow", "pair", "both", "mild"]
def render():
    schedule = random.Random(332)
    report = {}
    with tempfile.TemporaryDirectory() as tmp:
        for scene, counts in plans.items():
            refs = [read_pfm(Path("out/direct_budget_refs") / f"{scene}_{s}.pfm").astype(float)
                    for s in ("ref", "ref2")]
            rows = []
            for seed in range(211, 226):
                row = {}
                order = list(zip(modes, counts))
                schedule.shuffle(order)
                for mode, spp in order:
                    flags = ["--antithetic-camera"] if mode in ("pair", "both", "mild") else []
                    if mode in ("shadow", "both", "mild"):
                        flags += ["--shadow-roulette", "0.1" if mode == "mild" else "0.5"]
                    path = Path(tmp) / "frame.pfm"
                    subprocess.run(["build/rt_render", f"scenes/{scene}.rt", str(path),
                                    str(spp), str(seed), "8", *flags], check=True, stdout=subprocess.DEVNULL)
                    stats = json.loads(path.with_suffix(".pfm.json").read_text())
                    assert stats["antithetic_camera"] == ("--antithetic-camera" in flags)
                    x = read_pfm(path).astype(float)
                    mse = float(np.mean((x-refs[0])*(x-refs[1])))
                    assert np.isfinite(mse) and mse > 0
                    row[mode] = [stats["render_ms"], mse, stats["shadow_rays"]]
                rows.append(row)
            report[scene] = dict(spp=dict(zip(modes, counts)), first_seed=211, rows=rows)
    Path("out/pair-target.json").write_text(json.dumps(report, indent=2)+"\n")
    return report


def summarize(data):
    for scene, experiment in data.items():
        rows = experiment["rows"]
        ix = np.random.default_rng(512).integers(len(rows), size=(10000, len(rows)))
        def metrics(mode):
            a = np.array([row[mode] for row in rows])
            return np.stack([np.median(a[ix, 0], axis=1), a[ix, 1].mean(axis=1)], axis=1)
        baseline = metrics("base")
        for mode in experiment["spp"]:
            a = np.array([row[mode] for row in rows])
            ratio = metrics(mode) / baseline
            print(scene, mode, round(np.median(a[:, 0]), 2), round(a[:, 1].mean(), 6),
                  round(a[:, 2].mean()), np.quantile(ratio, [.025, .975], axis=0).round(3).tolist())


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--read", type=Path)
    args = parser.parse_args()
    summarize(json.loads(args.read.read_text()) if args.read else render())
