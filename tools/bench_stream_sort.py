"""Replay captured visibility rays through Embree with bounded sorting."""
import gzip
import json
import os
from pathlib import Path
import statistics
import subprocess

from bench_near_min import scenes

ROOT = Path("out/stream-sort")
BUILD = Path("out/stream-sort-build")
SEEDS = (601, 709, 811)


def quantile95(values):
    return sorted(values)[int(.95 * (len(values) - 1))]


def summarize(runs):
    result = {}
    for scene in dict.fromkeys(r["scene"] for r in runs):
        group = [r for r in runs if r["scene"] == scene]
        methods = []
        for i, method in enumerate(group[0]["data"]["methods"]):
            phases = [[], [], [], []]
            ratios = []
            for run in group:
                for trial in run["data"]["rounds"]:
                    times = {row[0]: row[1:] for row in trial}
                    baseline = times[3][3]  # original, width 8, incoherent
                    ratios.append(baseline / times[i][3])
                    for p, t in zip(phases, times[i]):
                        p.append(t)
            methods.append(dict(**method,
                                median_ms=[statistics.median(p) for p in phases],
                                p95_total_ms=quantile95(phases[3]),
                                paired_speedup=statistics.median(ratios)))
        result[scene] = dict(rays=sum(r["data"]["rays"] for r in group),
                             cpu_visibility_mismatches=sum(
                                 r["data"]["cpu_visibility_mismatches"] for r in group),
                             methods=methods)
    return result


def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    env = os.environ.copy()
    env["PATH"] = str(Path("out/embree450/bin").resolve()) + os.pathsep + env["PATH"]
    inputs = scenes()
    for name in ("many_lights", "rough", "specular", "triangles"):
        inputs[name] = Path("scenes", name + ".rt").read_text()
    runs = []
    for name, text in inputs.items():
        scene = ROOT / (name + ".rt")
        scene.write_text(text)
        for seed in SEEDS:
            output = ROOT / "trial.json"
            subprocess.run([str(BUILD / "rt_stream_sort.exe"), str(scene), str(output),
                            str(seed), "8", "4", "grid" if name == "many_lights" else "power"],
                           check=True, env=env)
            runs.append(dict(scene=name, seed=seed, data=json.loads(output.read_text())))
        with gzip.open(ROOT / "raw.json.gz", "wt", encoding="utf-8") as f:
            json.dump(runs, f, separators=(",", ":"))
        summary = summarize(runs)
        (ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        best = max(summary[name]["methods"], key=lambda m: m["paired_speedup"])
        print(name, "best", best["key"], best["width"], best["coherent"], best["window"],
              round(best["paired_speedup"], 3), flush=True)


if __name__ == "__main__":
    main()
