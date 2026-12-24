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
for _ in range(5):
    raw = subprocess.check_output([str(root / "out/openpgl_probe.exe")], env=env, text=True)
    trial = json.loads(raw)
    for run in trial["runs"]:
        se = (run["variance"] / 100000) ** 0.5
        if abs(run["mean"] - 4.9204) > 6 * se:
            raise ValueError(f"Unexpected integral estimate: {run}")
    trials.append(trial)
summary = {}
for mode, name in enumerate(("cosine", "mixture")):
    runs = [r for trial in trials for r in trial["runs"] if r["mode"] == mode]
    summary[name] = {
        key: statistics.median(r[key] for r in runs)
        for key in ("mean", "variance", "ms")
    }
summary["collect_ms"] = statistics.median(t["collect_ms"] for t in trials)
summary["build_ms"] = statistics.median(t["build_ms"] for t in trials)
summary["serialized_field_bytes"] = (root / "out/openpgl-probe-field.bin").stat().st_size
result = {"reference": 4.9204, "samples_per_run": 100000, "summary": summary, "trials": trials}
dest = root / "docs/measurements/openpgl-v071-cpu.json"
dest.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=2))
