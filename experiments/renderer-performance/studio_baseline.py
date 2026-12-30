"""Run from the repository root against a Studio-compatible Junkshop export."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import time

from studio_service import Studio


def benchmark(scene):
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    os.environ.update(RT_STUDIO_GLASS="1", RT_STUDIO_NORMAL="1", RT_STUDIO_NTC="quality")
    result = {"scene_sha256": hashlib.file_digest(scene.open("rb"), "sha256").hexdigest(),
              "runs": []}
    for api in ("dxr", "vulkan", "vulkan", "dxr"):
        output = Path("out/maintenance-bench") / (api + ".pfm")
        with Studio(api, scene, output, 12) as studio:
            studio.render()
            studio.trace()
            gpu, wall = [], []
            for _ in range(10):
                start = time.perf_counter()
                sample = studio.trace()
                wall.append(round((time.perf_counter() - start) * 1000, 3))
                gpu.append(sample["gpu_ms"])
            result["runs"].append(dict(api=api, gpu_ms=gpu, request_ms=wall,
                                       pfm_sha256=hashlib.sha256(output.read_bytes()).hexdigest()))
    for api in ("dxr", "vulkan"):
        values = sorted(v for run in result["runs"] if run["api"] == api for v in run["gpu_ms"])
        result[api] = dict(median_ms=statistics.median(values), p95_ms=values[18])
    return result


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(json.dumps(benchmark(Path(sys.argv[1])), indent=2) + "\n")
