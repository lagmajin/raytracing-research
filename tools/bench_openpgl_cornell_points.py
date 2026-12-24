import json
import os
from pathlib import Path
import statistics
import subprocess

root = Path(__file__).resolve().parents[1]
env = os.environ.copy()
env["PATH"] = os.pathsep.join([
    str(root / "out/openpgl-build/openpgl"),
    str(root / "out/tbb-openpgl/oneapi-tbb-2023.3.0/redist/intel64/vc14"),
    env["PATH"],
])
points = [(0, 0, .6), (-.8, 0, -.8), (-.45, 0, -.5)]
results = []
for point_id, point in enumerate(points):
    training = []
    for seed in (71001, 72001, 73001):
        trials = []
        for _ in range(2):
            raw = subprocess.check_output([
                str(root / "out/openpgl_cornell_probe.exe"), str(point_id), str(seed)
            ], cwd=root, env=env, text=True)
            trials.append(json.loads(raw))
        reference = trials[0]["reference"]["mean"]
        summary = {
            "training_seed": seed,
            "collect_ms": statistics.median(t["collect_ms"] for t in trials),
            "build_ms": statistics.median(t["build_ms"] for t in trials),
        }
        for mixed, name in enumerate(("cosine", "mixture")):
            runs = [r for r in trials[0]["runs"] if r["mixed"] == mixed]
            times = [r["ms"] for t in trials for r in t["runs"] if r["mixed"] == mixed]
            summary[name] = {
                "mean": statistics.mean(r["mean"] for r in runs),
                "rmse": statistics.mean((r["mean"]-reference)**2 for r in runs)**.5,
                "variance": statistics.mean(r["variance"] for r in runs),
                "ms": statistics.median(times),
            }
        a, b = summary["cosine"], summary["mixture"]
        summary["variance_time_ratio"] = b["variance"]*b["ms"]/(a["variance"]*a["ms"])
        training.append({"summary": summary, "trials": trials})
    results.append({"point": point, "training": training})
result = {"samples_per_run": 8192, "points": results}
(root / "docs/measurements/openpgl-cornell-points.json").write_text(
    json.dumps(result, indent=2) + "\n", encoding="utf-8"
)
for point in results:
    print(point["point"])
    for trial in point["training"]:
        s = trial["summary"]
        print(s["training_seed"], "RMSE", round(s["cosine"]["rmse"], 5),
              round(s["mixture"]["rmse"], 5), "Vt", round(s["variance_time_ratio"], 3),
              "train ms", round(s["collect_ms"]+s["build_ms"], 2))
