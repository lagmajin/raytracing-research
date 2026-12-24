"""Measure DXR counter modes with balanced execution order."""
import argparse
import json
import re
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]
MODES = {"stats": [], "wave": ["--wave-stats"], "off": ["--no-stats"]}
COUNTERS = ("bounce_rays", "shadow_rays", "zero_skipped", "bounded_skipped", "max_pixel_omitted_bound")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-stats")
    p.add_argument("--sizes", nargs="+", type=int, default=[64, 256, 512])
    p.add_argument("--scenes", nargs="+", choices=["cornell", "many_lights", "specular"],
                   default=["cornell", "many_lights", "specular"])
    p.add_argument("--seeds", nargs="+", type=int, default=[107, 239, 419])
    p.add_argument("--spp", type=int, default=32)
    p.add_argument("--repeats", type=int, default=7)
    args = p.parse_args()
    if args.repeats < 1 or min(args.sizes + [args.spp]) < 1:
        p.error("positive sizes, spp and repeats required")
    out, build = args.out.resolve(), args.build.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in args.scenes:
        source = (ROOT / "scenes" / (name + ".rt")).read_text(encoding="utf-8-sig")
        for size in args.sizes:
            scene = out / f"{name}-{size}.rt"
            scene.write_text(re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {size} {size}", source, count=1),
                             encoding="utf-8")
            for i, seed in enumerate(args.seeds):
                order = list(MODES)
                offset = i % len(order)
                order = order[offset:] + order[:offset]
                images, meta = {}, {}
                for mode in order:
                    image = out / "render.pfm"
                    cmd = [str(build / "rt_dxr.exe"), str(scene), str(image), str(args.spp), str(seed), "6",
                           "--camera-strata", "--resident", str(args.repeats), *MODES[mode]]
                    start = time.perf_counter()
                    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                    wall = (time.perf_counter() - start) * 1000
                    images[mode] = read_pfm(image).astype(float)
                    data = json.loads(Path(str(image) + ".json").read_text())
                    assert np.isfinite(images[mode]).all() and images[mode].min() >= 0
                    assert data["stats_enabled"] == (mode != "off")
                    assert data["wave_stats"] == (mode == "wave")
                    meta[mode] = dict(gpu_ms=[x[0] for x in data["resident_ms"]],
                                      submit_wall_ms=[x[1] for x in data["resident_ms"]],
                                      process_ms=wall, pso_ms=data["pso_ms"], as_ms=data["gpu_as_build_ms"],
                                      counters={k: data[k] for k in COUNTERS})
                assert meta["stats"]["counters"] == meta["wave"]["counters"], (name, size, seed, "counter mismatch")
                delta = {m: float(np.max(np.abs(images[m] - images["stats"]))) for m in MODES}
                if max(delta.values()) != 0:
                    raise AssertionError((name, size, seed, delta))
                rows.append(dict(scene=name, size=size, spp=args.spp, seed=seed, order=order,
                                 max_image_delta=delta, modes=meta))
                (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
            print(name, size, "done", flush=True)
    for name in args.scenes:
        for size in args.sizes:
            group = [r for r in rows if (r["scene"], r["size"]) == (name, size)]
            for mode in ("wave", "off"):
                ratios = []
                walls = []
                for row in group:
                    base, alt = row["modes"]["stats"], row["modes"][mode]
                    ratios.extend(a/b for a,b in zip(alt["gpu_ms"], base["gpu_ms"]))
                    walls.extend(a/b for a,b in zip(alt["submit_wall_ms"], base["submit_wall_ms"]))
                print(name, size, mode, "GPU/wall ratio", round(statistics.median(ratios), 4),
                      round(statistics.median(walls), 4), flush=True)


if __name__ == "__main__":
    main()
