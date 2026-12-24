"""Compare stable counting buckets to comparison sorting on shadow streams."""
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys

from bench_near_min import scenes
from bench_stream_sort import summarize, SEEDS

CONFIRM = "--confirm" in sys.argv
ROOT = Path("out/stream-bucket-confirm" if CONFIRM else "out/stream-bucket")


def main():
    ROOT.mkdir(exist_ok=True, parents=True)
    env = os.environ.copy()
    env["PATH"] = str(Path("out/embree450/bin").resolve()) + os.pathsep + env["PATH"]
    inputs = scenes()
    if CONFIRM:
        inputs = {name: inputs[name] for name in ("grid", "layers")}
    else:
        for name in ("many_lights", "rough", "specular", "triangles"):
            inputs[name] = Path("scenes", name + ".rt").read_text()
    runs = []
    for name, text in inputs.items():
        scene = ROOT / (name + ".rt")
        scene.write_text(text)
        for seed in ((907, 1009, 1103, 1201, 1301) if CONFIRM else SEEDS):
            output = ROOT / "trial.json"
            subprocess.run(["out/stream-sort-build/rt_stream_sort.exe", str(scene), str(output),
                            str(seed), "8", "16" if CONFIRM else "4",
                            "grid" if name == "many_lights" else "power",
                            "bucket-focus" if CONFIRM else "bucket"], check=True, env=env)
            runs.append(dict(scene=name, seed=seed, data=json.loads(output.read_text())))
        with gzip.open(ROOT / "raw.json.gz", "wt", encoding="utf-8") as f:
            json.dump(runs, f, separators=(",", ":"))
        summary = summarize(runs)
        (ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        candidates = [m for m in summary[name]["methods"] if m["counting"]]
        best = max(candidates, key=lambda m: m["paired_speedup"])
        print(name, best["key"], best["bins_per_axis"], best["window"],
              "speedup", round(best["paired_speedup"], 3), flush=True)


if __name__ == "__main__":
    main()
