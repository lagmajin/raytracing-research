"""Measure complete process and image composition costs for saved allocations."""
import json
import os
from pathlib import Path
import subprocess
import time
import numpy as np
from reference import read_pfm


def run(name):
    root = Path("out/depth-mlmc")/name
    config = json.loads((root/"results.json").read_text())
    counts = config["allocation"]
    image = root/"wall.pfm"
    def render(depth, spp, seed):
        subprocess.run([os.environ.get("RT_RENDER_EXE", "build-x64/rt_render.exe"),
            str(root/"scene.rt"), str(image), str(spp), str(seed), str(depth),
            "--camera-iid", "--light-sampling", "power", "--sah", "--avx2",
            "--compact8", "--near-auto", "--workers", "8"], check=True, stdout=subprocess.DEVNULL)
        return read_pfm(image).astype(float)
    def execute(mode, seed):
        if mode == "direct":
            return render(6, 32, seed)
        base = render(2, counts[0], seed)
        mid = render(4, counts[1], seed+1)-render(2, counts[1], seed+1)
        top = render(6, counts[2], seed+2)-render(4, counts[2], seed+2)
        return base+mid+top
    rows = []
    for i in range(7):
        for mode in (("direct", "mlmc") if i%2 else ("mlmc", "direct")):
            start = time.perf_counter()
            result = execute(mode, 6101+i*10)
            elapsed = (time.perf_counter()-start)*1000
            assert np.isfinite(result).all()
            rows.append(dict(round=i, mode=mode, wall_ms=elapsed))
    print(name, [(mode, round(float(np.median([r["wall_ms"] for r in rows
          if r["mode"] == mode])), 2)) for mode in ("direct", "mlmc")])
    return rows


if __name__ == "__main__":
    data = {name: run(name) for name in ("cornell", "rough")}
    Path("out/depth-mlmc/wall.json").write_text(json.dumps(data, indent=2)+"\n")
