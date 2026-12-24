"""Measure conservative temporal RIS reset after a light geometry change."""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build-agility/rt_dxr.exe")
    parser.add_argument("--scene", default="scenes/many_lights.rt")
    parser.add_argument("--seeds", type=int, default=12)
    parser.add_argument("--resident", type=int, default=15)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.seeds, args.resident) < 1:
        parser.error("Counts must be positive")

    rows = []
    identical_images = True
    with tempfile.TemporaryDirectory(prefix="light-geometry-reset-") as directory:
        image = Path(directory) / "image.pfm"
        for seed in range(731, 731 + args.seeds):
            rendered = {}
            order = ("outside", "reset") if seed % 2 else ("reset", "outside")
            for mode in order:
                command = [args.exe, args.scene, str(image), "1", str(seed), "4",
                           "--no-stats", "--static-no-stats"]
                if mode == "outside":
                    command += ["--temporal-ris", "8", "1000000"]
                else:
                    command += ["--temporal-ris", "8", "0.18",
                                "--previous-light-geometry-changed"]
                command += ["--resident", str(args.resident)]
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                rendered[mode] = image.read_bytes()
                stats = json.loads(Path(str(image) + ".json").read_text(encoding="utf-8"))
                times = np.asarray(stats["resident_ms"], dtype=float)
                rows.append(dict(seed=seed, mode=mode,
                    gpu_ms=float(np.median(times[:, 0])),
                    wall_ms=float(np.median(times[:, 1])),
                    history_accepted=int(stats["history_accepted"]),
                    history_rejected=int(stats["history_rejected"]),
                    history_record_bytes=int(stats["history_record_bytes"]),
                    previous_light_geometry_changed=stats["previous_light_geometry_changed"]))
            if rendered["outside"] != rendered["reset"]:
                identical_images = False
                raise ValueError(f"Out-of-frame and reset images differ at seed {seed}")
            reset = next(row for row in rows if row["seed"] == seed and row["mode"] == "reset")
            outside = next(row for row in rows if row["seed"] == seed and row["mode"] == "outside")
            if (reset["history_accepted"] != 0 or not reset["previous_light_geometry_changed"] or
                    reset["history_record_bytes"] != 0 or outside["history_record_bytes"] == 0):
                raise ValueError(f"History was not rejected at seed {seed}")

    summary = {}
    for mode in ("outside", "reset"):
        group = [row for row in rows if row["mode"] == mode]
        summary[mode] = {key: float(np.median([row[key] for row in group]))
                         for key in ("gpu_ms", "wall_ms")}
    by_seed = {seed: {row["mode"]: row for row in rows if row["seed"] == seed}
               for seed in range(731, 731 + args.seeds)}
    paired = {}
    rng = np.random.default_rng(20261224)
    for metric in ("gpu_ms", "wall_ms"):
        delta = np.asarray([by_seed[seed]["reset"][metric] - by_seed[seed]["outside"][metric]
                            for seed in by_seed])
        bootstrap = rng.choice(delta, size=(20000, len(delta)), replace=True).mean(axis=1)
        paired[metric] = dict(mean_reset_minus_outside_ms=float(delta.mean()),
                              ci95_mean_ms=[float(x) for x in np.quantile(bootstrap, [.025, .975])],
                              median_reset_minus_outside_ms=float(np.median(delta)))
    result = dict(scene=args.scene, seeds=args.seeds, resident=args.resident,
                  identical_images=identical_images, summary=summary, paired=paired, rows=rows)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
