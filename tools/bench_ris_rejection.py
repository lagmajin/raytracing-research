"""Compare discarded-history generation with early rejection."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--baseline", required=True, help="Executable before early rejection")
    p.add_argument("--optimized", default="build-agility/rt_dxr.exe")
    p.add_argument("--scene", default="scenes/many_lights.rt")
    p.add_argument("--light-index", type=int, default=6)
    p.add_argument("--seeds", type=int, default=12)
    p.add_argument("--resident", type=int, default=15)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if min(a.seeds, a.resident) < 1:
        p.error("Counts must be positive")
    rows = []
    with tempfile.TemporaryDirectory(prefix="ris-reject-") as directory:
        image = Path(directory) / "image.pfm"
        for seed in range(701, 701+a.seeds):
            outputs = {}
            order = ("baseline", "optimized") if seed % 2 else ("optimized", "baseline")
            for mode in order:
                exe = a.baseline if mode == "baseline" else a.optimized
                subprocess.run([exe, a.scene, str(image), "1", str(seed), "4",
                    "--no-stats", "--static-no-stats", "--temporal-ris", "8", ".18",
                    "--previous-light-scale", "0", "--previous-light-index", str(a.light_index),
                    "--resident", str(a.resident)], check=True, stdout=subprocess.DEVNULL)
                outputs[mode] = image.read_bytes()
                stats = json.loads(Path(str(image)+".json").read_text())
                times = np.asarray(stats["resident_ms"])
                rows.append(dict(seed=seed, mode=mode, gpu_ms=float(np.median(times[:, 0])),
                    wall_ms=float(np.median(times[:, 1])), accepted=stats["history_accepted"]))
            if outputs["baseline"] != outputs["optimized"]:
                raise ValueError(f"Image mismatch at seed {seed}")
    summary = {}
    for mode in ("baseline", "optimized"):
        group = [r for r in rows if r["mode"] == mode]
        summary[mode] = {k: float(np.median([r[k] for r in group])) for k in ("gpu_ms", "wall_ms")}
    a.output.write_text(json.dumps(dict(scene=a.scene, seeds=a.seeds, resident=a.resident,
        identical_images=True, summary=summary, rows=rows), indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
