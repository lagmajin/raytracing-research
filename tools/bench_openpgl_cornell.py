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
trials = []
for _ in range(3):
    raw = subprocess.check_output(
        [str(root / "out/openpgl_cornell_probe.exe")], cwd=root, env=env, text=True
    )
    trials.append(json.loads(raw))
reference = trials[0]["reference"]
summary = {
    "reference": reference,
    "collect_ms": statistics.median(t["collect_ms"] for t in trials),
    "build_ms": statistics.median(t["build_ms"] for t in trials),
}
for mixed, name in enumerate(("cosine", "mixture")):
    # Repeated processes reuse seeds, so only the first contributes to error.
    runs = [r for r in trials[0]["runs"] if r["mixed"] == mixed]
    times = [r["ms"] for t in trials for r in t["runs"] if r["mixed"] == mixed]
    summary[name] = {
        "mean": statistics.mean(r["mean"] for r in runs),
        "rmse_to_reference": statistics.mean(
            (r["mean"] - reference["mean"]) ** 2 for r in runs
        ) ** 0.5,
        "variance": statistics.mean(r["variance"] for r in runs),
        "ms": statistics.median(times),
    }
result = {"samples_per_run": 8192, "summary": summary, "trials": trials}
(root / "docs/measurements/openpgl-cornell-cpu.json").write_text(
    json.dumps(result, indent=2) + "\n", encoding="utf-8"
)
print(json.dumps(summary, indent=2))
