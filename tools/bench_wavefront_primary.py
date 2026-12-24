"""Compare inline and two-dispatch primary-ray AOV paths."""
from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from reference import read_pfm

BUILD = ROOT / "build" / "rt_dxr.exe"
OUT = ROOT / "out" / "wavefront-primary"
RESULT = ROOT / "docs" / "measurements" / "wavefront-primary.json"
RUNS = 31
SCENES = ("cornell", "many_lights", "specular")
SEEDS = (107, 239, 419)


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
            order = ["inline", "staged"]
            random.Random(seed ^ sum(map(ord, scene_name))).shuffle(order)
            images = {}
            measurements = {}
            for mode in order:
                output = OUT / f"{scene_name}-{seed}-{mode}.pfm"
                command = [str(BUILD), str(scene), str(output), "1", str(seed), "1",
                           "--resident", str(RUNS)]
                if mode == "inline":
                    command += ["--no-stats", "--probe", "5"]
                else:
                    command += ["--wavefront-primary"]
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                metadata = json.loads(Path(str(output) + ".json").read_text())
                if len(metadata["resident_ms"]) != RUNS:
                    raise RuntimeError(f"Unexpected resident sample count: {scene_name}/{seed}/{mode}")
                times = np.asarray(metadata["resident_ms"], dtype=np.float64)[:, 0]
                if not np.isfinite(times).all() or np.any(times <= 0):
                    raise RuntimeError(f"Invalid GPU timestamps: {scene_name}/{seed}/{mode}")
                image = read_pfm(output)
                if not np.isfinite(image).all():
                    raise RuntimeError(f"Non-finite output: {scene_name}/{seed}/{mode}")
                images[mode] = image
                measurements[mode] = {
                    "adapter": metadata["adapter"],
                    "gpu_dispatch_ms": times.tolist(),
                    "gpu_dispatch_median_ms": float(np.median(times)),
                    "pso_ms": metadata["pso_ms"],
                    "ray_buffer_bytes": metadata["wavefront_ray_bytes"],
                    "shader_bytes": metadata["shader_bytes"],
                }
            if images["inline"].shape != images["staged"].shape:
                raise RuntimeError(f"Image dimensions differ: {scene_name}/{seed}")
            delta = images["inline"] - images["staged"]
            max_abs = float(np.max(np.abs(delta)))
            rms = float(np.sqrt(np.mean(delta * delta)))
            exact = bool(np.array_equal(images["inline"], images["staged"]))
            if not exact:
                raise RuntimeError(f"Inline/staged AOV mismatch: {scene_name}/{seed}, max={max_abs}")
            ratio = (measurements["inline"]["gpu_dispatch_median_ms"] /
                     measurements["staged"]["gpu_dispatch_median_ms"])
            rows.append({"scene": scene_name, "size": 512, "seed": seed,
                         "runs_per_mode": RUNS, "image_exact": exact,
                         "max_abs": max_abs, "rms": rms,
                         "inline_over_staged": ratio, "modes": measurements})
            RESULT.write_text(json.dumps({
                "device": measurements["inline"]["adapter"],
                "measurement": "GPU timestamp around dispatchRender only; AS build, PSO, readback, and file output excluded",
                "staged_path": "generate camera rays -> UAV barrier -> intersect and write primary normal/roughness",
                "queue_capacity_rays": 512 * 512,
                "ray_record_bytes": 32,
                "runs_per_mode": RUNS,
                "rows": rows,
            }, indent=2) + "\n")
            print(scene_name, seed,
                  f"inline={measurements['inline']['gpu_dispatch_median_ms']:.6f}ms",
                  f"staged={measurements['staged']['gpu_dispatch_median_ms']:.6f}ms",
                  f"ratio={ratio:.4f}", "exact", flush=True)


if __name__ == "__main__":
    main()
