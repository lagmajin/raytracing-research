"""Compare a compact reflected-ray stage with the inline probe-6 path."""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "rt_dxr.exe"
OUT = ROOT / "out" / "wavefront-bounce"
RESULT = ROOT / "docs" / "measurements" / "wavefront-bounce.json"
RUNS = 31
SCENES = ("cornell", "many_lights", "specular")
SEEDS = (107, 239, 419)
MAX_ABS_TOLERANCE = 1e-5


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for scene_name in SCENES:
        source = (ROOT / "scenes" / f"{scene_name}.rt").read_text()
        scene = OUT / f"{scene_name}-512.rt"
        if "size 64 64" not in source:
            raise RuntimeError(f"Expected 64x64 source scene: {scene_name}")
        scene.write_text(source.replace("size 64 64", "size 512 512", 1))
        for seed in SEEDS:
            order = ["inline", "wavefront_bounce"]
            random.Random(seed ^ sum(map(ord, scene_name))).shuffle(order)
            images = {}
            measurements = {}
            for mode in order:
                output = OUT / f"{scene_name}-{seed}-{mode}.pfm"
                command = [str(BUILD), str(scene), str(output), "1", str(seed), "2",
                           "--resident", str(RUNS)]
                if mode == "inline":
                    command += ["--no-stats", "--probe", "6"]
                else:
                    command += ["--wavefront-bounce"]
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                metadata = json.loads(Path(str(output) + ".json").read_text())
                if len(metadata["resident_ms"]) != RUNS:
                    raise RuntimeError(f"Unexpected resident sample count: {scene_name}/{seed}/{mode}")
                times = np.asarray(metadata["resident_ms"], dtype=np.float64)[:, 0]
                if not np.isfinite(times).all() or np.any(times <= 0):
                    raise RuntimeError(f"Invalid GPU timestamps: {scene_name}/{seed}/{mode}")
                aov = np.frombuffer(Path(str(output) + ".aov.raw").read_bytes(), dtype=np.float32).copy()
                if not np.isfinite(aov).all():
                    raise RuntimeError(f"Non-finite AOV: {scene_name}/{seed}/{mode}")
                images[mode] = aov
                measurements[mode] = {
                    "adapter": metadata["adapter"],
                    "gpu_dispatch_ms": times.tolist(),
                    "gpu_dispatch_median_ms": float(np.median(times)),
                    "queue_count": metadata["wavefront_queue_count"],
                    "queue_capacity": metadata["wavefront_queue_capacity_rays"],
                    "queue_record_bytes": metadata["wavefront_queue_record_bytes"],
                    "queue_bytes": metadata["wavefront_queue_bytes"],
                    "stages": metadata["wavefront_stages"],
                }
            if images["inline"].shape != images["wavefront_bounce"].shape:
                raise RuntimeError(f"AOV dimensions differ: {scene_name}/{seed}")
            delta = images["inline"] - images["wavefront_bounce"]
            max_abs = float(np.max(np.abs(delta)))
            rms = float(np.sqrt(np.mean(delta * delta)))
            if max_abs > MAX_ABS_TOLERANCE:
                raise RuntimeError(f"AOV mismatch: {scene_name}/{seed}, max={max_abs}")
            ratio = (measurements["inline"]["gpu_dispatch_median_ms"] /
                     measurements["wavefront_bounce"]["gpu_dispatch_median_ms"])
            rows.append({"scene": scene_name, "size": 512, "seed": seed,
                         "runs_per_mode": RUNS, "max_abs": max_abs, "rms": rms,
                         "within_float_tolerance": True, "inline_over_wavefront": ratio,
                         "modes": measurements})
            RESULT.write_text(json.dumps({
                "device": measurements["inline"]["adapter"],
                "measurement": "GPU timestamp around all ray-generation, primary-intersect, compact-enqueue, and secondary-intersect/scatter dispatches; AS build, PSO, readback, and file output excluded",
                "path": "center camera ray -> primary intersection -> mirror classification/secondary ray append -> secondary intersection and probe-6 AOV scatter",
                "queue_record_bytes": 28,
                "runs_per_mode": RUNS,
                "max_abs_tolerance": MAX_ABS_TOLERANCE,
                "rows": rows,
            }, indent=2) + "\n")
            print(scene_name, seed,
                  f"inline={measurements['inline']['gpu_dispatch_median_ms']:.6f}ms",
                  f"wavefront={measurements['wavefront_bounce']['gpu_dispatch_median_ms']:.6f}ms",
                  f"ratio={ratio:.4f}", f"max_abs={max_abs:.3g}",
                  f"queue={measurements['wavefront_bounce']['queue_count']}", flush=True)


if __name__ == "__main__":
    main()
