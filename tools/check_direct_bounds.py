"""Check paired CPU images against the recorded direct-light omission bound."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import tempfile

import numpy as np

from reference import read_pfm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", default="build/rt_render.exe" if os.name == "nt" else "build/rt_render")
    parser.add_argument("--spp", type=int, default=64)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--report", default="out/direct-bounds.json")
    args = parser.parse_args()
    if args.spp < 1 or args.repeats < 1:
        parser.error("spp and repeats must be positive")
    report = {"spp": args.spp, "first_seed": 42, "repeats": args.repeats,
              "depth": 8, "epsilon": 0.01, "scenes": {}}
    schedule = random.Random(128)
    with tempfile.TemporaryDirectory() as tmp:
        for scene in ("cornell", "fog"):
            runs = []
            for repeat in range(args.repeats):
                images, stats = {}, {}
                modes = [("base", []), ("eager", ["--eager-shadows"]),
                         ("bound", ["--direct-bound", "0.01"])]
                schedule.shuffle(modes)
                for mode, flags in modes:
                    path = Path(tmp) / f"{scene}_{mode}.pfm"
                    subprocess.run([args.exe, f"scenes/{scene}.rt", str(path),
                                    str(args.spp), str(42 + repeat), "8", *flags],
                                   check=True, stdout=subprocess.DEVNULL)
                    images[mode] = read_pfm(path).astype(np.float64)
                    stats[mode] = json.loads(Path(str(path) + ".json").read_text(encoding="utf-8"))
                zero_diff = float(np.max(np.abs(images["base"] - images["eager"])))
                bound_diff = float(np.max(np.abs(images["base"] - images["bound"])))
                recorded = stats["bound"]["max_pixel_omitted_bound"]
                # PFM and JSON round the double-precision values when writing.
                assert zero_diff <= 2e-6, (scene, zero_diff)
                assert bound_diff <= recorded + 2e-6, (scene, bound_diff, recorded)
                runs.append({
                    "seed": 42 + repeat, "eager_max_abs_diff": zero_diff,
                    "bound_max_abs_diff": bound_diff, "recorded_max_pixel_bound": recorded,
                    "shadow_rays": {k: v["shadow_rays"] for k, v in stats.items()},
                    "render_ms": {k: v["render_ms"] for k, v in stats.items()},
                })
            report["scenes"][scene] = {
                "runs": runs,
                "median_render_ms": {mode: statistics.median(r["render_ms"][mode] for r in runs)
                                     for mode in ("base", "eager", "bound")},
            }
    output = Path(args.report)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
