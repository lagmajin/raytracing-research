"""Measure texture error and temporal error differences during a sensor pan."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from reference import read_pfm

p = argparse.ArgumentParser()
p.add_argument("--exe", default="build-agility/rt_ray_cone_probe.exe")
p.add_argument("--angle", type=float, default=15)
p.add_argument("--mode", choices=("floor", "mirror"), default="floor")
p.add_argument("--ss", type=int, default=32)
args = p.parse_args()
errors = {name: [] for name in ("fixed", "cone", "differential")}
energy = []
with tempfile.TemporaryDirectory() as directory:
    for i, phase in enumerate((0, .25, .5, .75)):
        prefix = Path(directory)/str(i)
        subprocess.run([args.exe, str(args.ss), str(prefix), str(args.angle), args.mode,
                        str(phase)], check=True, stdout=subprocess.DEVNULL)
        ref = read_pfm(f"{prefix}-reference.pfm")
        energy.append(np.mean(ref**2))
        for name in errors:
            errors[name].append(read_pfm(f"{prefix}-{name}.pfm")-ref)
scale = float(np.mean(energy))
result = {}
for name, frames in errors.items():
    frames = np.asarray(frames)
    result[name] = {
        "relative_rmse": float(np.sqrt(np.mean(frames**2)/scale)),
        "temporal_error_delta": float(np.sqrt(np.mean(np.diff(frames, axis=0)**2)/scale)),
    }
print(json.dumps({"mode": args.mode, "angle": args.angle, "reference_spp": args.ss**2,
                  "sensor_offsets_pixels": [0, .25, .5, .75], "results": result}, indent=2))
