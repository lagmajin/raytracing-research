"""Compare serial and resident DXR renders of an already prepared Bedroom variant."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np
from bedroom_effects import read_pfm


def measure(renderer, scene, folder, batch):
    frame = folder/"image.pfm"
    gpu = 0.
    total = None
    start = time.perf_counter()
    for seed in range(42, 43 if batch else 54):
        args = [renderer, scene, frame, "32", str(seed), "8"]
        if batch:
            args += ["--batch-passes", "12"]
        subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
        meta = json.loads(frame.with_suffix(".pfm.json").read_text())
        gpu += meta["gpu_dispatch_ms"]
        sample = read_pfm(frame)
        if total is None:
            total = sample
        else:
            total += sample
    result = total if batch else total/12
    print("resident" if batch else "separate", "wall_s", time.perf_counter()-start,
          "gpu_dispatch_ms", gpu, flush=True)
    return result.astype(np.float32)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        original = measure(sys.argv[1], Path(sys.argv[2]), Path(tmp), False)
        resident = measure(sys.argv[1], Path(sys.argv[2]), Path(tmp), True)
        assert np.isfinite(resident).all()
        print("max_abs", np.max(np.abs(resident-original)))
        np.testing.assert_array_equal(original, resident)
