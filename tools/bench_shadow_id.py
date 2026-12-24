"""Compare original shadow streams with queues keyed by sampled light ID."""
import gzip
import json
import os
from pathlib import Path
import subprocess

from bench_near_min import scenes
from bench_stream_sort import SEEDS, summarize

ROOT = Path("out/shadow-id")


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
            subprocess.run(["out/stream-sort-build/rt_shadow_id.exe", str(scene), str(output),
                            str(seed), "8", "8", "grid" if name == "many_lights" else "power"],
                           check=True, env=env)
            runs.append(dict(scene=name, seed=seed, data=json.loads(output.read_text())))
        with gzip.open(ROOT / "raw.json.gz", "wt", encoding="utf-8") as f:
            json.dump(runs, f, separators=(",", ":"))
        summary = summarize(runs)
        for scene_name, data in summary.items():
            group = [r for r in runs if r["scene"] == scene_name]
            data["lights"] = group[0]["data"]["lights"]
            for i, method in enumerate(data["methods"]):
                data_slots = sum(r["data"]["methods"][i]["slots"] for r in group)
                method["input_fill"] = data["rays"] / data_slots
        (ROOT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
        best = max(summary[name]["methods"][5:], key=lambda m: m["paired_speedup"])
        print(name, best["width"], best["window"], "fill", round(best["input_fill"], 3),
              "speedup", round(best["paired_speedup"], 3), flush=True)


if __name__ == "__main__":
    main()
