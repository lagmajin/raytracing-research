"""Interleaved repeated GPU timing for reject versus mapped moving-sphere RIS."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--scene", default="scenes/cornell.rt")
    p.add_argument("--seeds", type=int, default=24)
    p.add_argument("--resident", type=int, default=31)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if a.seeds < 2 or a.resident < 3 or a.resident % 2 == 0:
        p.error("Use at least two seeds and an odd resident count >= 3")
    rows = []
    with tempfile.TemporaryDirectory(prefix="reprojection-timing-") as directory:
        image = Path(directory) / "image.pfm"
        for seed in range(801, 801+a.seeds):
            modes = ["reject+", "map+", "reject-", "map-"]
            if seed % 2 == 0:
                modes.reverse()
            for mode in modes:
                shift = ".7" if mode.endswith("+") else "-.7"
                cmd = [a.exe, a.scene, str(image), "1", str(seed), "4", "--no-stats",
                    "--static-no-stats", "--temporal-ris", "8", ".18",
                    "--previous-sphere-shift", shift, "--resident", str(a.resident)]
                if mode.startswith("map"):
                    cmd.append("--reproject-moving-sphere")
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                stats = json.loads(Path(str(image)+".json").read_text())
                values = np.asarray(stats["resident_ms"])
                if values.shape != (a.resident, 2) or not np.isfinite(values).all():
                    raise ValueError("Invalid resident timings")
                rows.append(dict(seed=seed, mode=mode, gpu_ms=values[:, 0].tolist(),
                    wall_ms=values[:, 1].tolist()))
    rng = np.random.default_rng(9921)
    summary = {}
    for sign in ("+", "-"):
        reject = np.array([r["gpu_ms"] for r in rows if r["mode"] == "reject"+sign])
        mapped = np.array([r["gpu_ms"] for r in rows if r["mode"] == "map"+sign])
        reject_wall = np.array([r["wall_ms"] for r in rows if r["mode"] == "reject"+sign])
        map_wall = np.array([r["wall_ms"] for r in rows if r["mode"] == "map"+sign])
        # Seed pairing plus within-run samples, bootstrap both levels.
        delta = mapped.mean(axis=1)-reject.mean(axis=1)
        draws = rng.integers(0, len(delta), size=(5000, len(delta)))
        ci = np.quantile(delta[draws].mean(axis=1), [.025, .975])
        wall_delta = map_wall.mean(axis=1)-reject_wall.mean(axis=1)
        wall_ci = np.quantile(wall_delta[draws].mean(axis=1), [.025, .975])
        summary[sign] = dict(reject_gpu_ms=float(reject.mean()), map_gpu_ms=float(mapped.mean()),
            gpu_delta_ms=float(delta.mean()), gpu_delta_ci95=ci.tolist(),
            reject_wall_ms=float(reject_wall.mean()), map_wall_ms=float(map_wall.mean()),
            wall_delta_ms=float(wall_delta.mean()), wall_delta_ci95=wall_ci.tolist())
    a.output.write_text(json.dumps(dict(scene=a.scene, seeds=a.seeds,
        resident=a.resident, summary=summary, rows=rows), indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    main()
