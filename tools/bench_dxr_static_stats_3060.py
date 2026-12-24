"""Compare runtime and compile-time disabled DXR statistics."""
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
MODES = {"stats": [], "dynamic": ["--no-stats"],
         "static": ["--no-stats", "--static-no-stats"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-static-stats")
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
                images, modes = {}, {}
                for mode in order:
                    image = out / "render.pfm"
                    cmd = [str(build / "rt_dxr.exe"), str(scene), str(image), str(args.spp),
                           str(seed), "6", "--camera-strata", "--resident", str(args.repeats), *MODES[mode]]
                    start = time.perf_counter()
                    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                    wall = (time.perf_counter() - start) * 1000
                    images[mode] = read_pfm(image).astype(float)
                    data = json.loads(Path(str(image) + ".json").read_text())
                    assert np.isfinite(images[mode]).all() and images[mode].min() >= 0
                    assert data["static_no_stats"] == (mode == "static")
                    assert data["stats_enabled"] == (mode == "stats")
                    modes[mode] = dict(gpu_ms=[x[0] for x in data["resident_ms"]],
                                       submit_wall_ms=[x[1] for x in data["resident_ms"]],
                                       process_ms=wall, pso_ms=data["pso_ms"], as_ms=data["gpu_as_build_ms"],
                                       shader_bytes=data["shader_bytes"])
                delta = {m: float(np.max(np.abs(images[m] - images["stats"]))) for m in MODES}
                if max(delta.values()) > 1e-6:
                    raise AssertionError((name, size, seed, delta))
                rows.append(dict(scene=name, size=size, seed=seed, spp=args.spp, order=order,
                                 max_image_delta=delta, modes=modes))
                (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
            print(name, size, "done", flush=True)
    for name in args.scenes:
        for size in args.sizes:
            group = [r for r in rows if (r["scene"], r["size"]) == (name, size)]
            for mode in ("dynamic", "static"):
                gpu = statistics.median(a/b for r in group for a,b in zip(
                    r["modes"][mode]["gpu_ms"],r["modes"]["dynamic"]["gpu_ms"]))
                wall = statistics.median(a/b for r in group for a,b in zip(
                    r["modes"][mode]["submit_wall_ms"],r["modes"]["dynamic"]["submit_wall_ms"]))
                print(name, size, mode, "GPU/wall vs dynamic", round(gpu,4), round(wall,4), flush=True)


if __name__ == "__main__":
    main()
