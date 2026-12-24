"""Scale sweep of paired DXR formula 15/17 against generic on RTX hardware."""
import argparse
import json
import random
import re
import statistics
import subprocess
import time
from pathlib import Path

import numpy as np
from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--dxc", type=Path, default=ROOT / "out/dxc-v1.8.2505.1/sdk/bin/x64/dxc.exe")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-scale")
    p.add_argument("--sizes", type=int, nargs="+", default=[64, 256, 512])
    p.add_argument("--spp", type=int, nargs="+", default=[16, 64])
    p.add_argument("--seeds", type=int, nargs="+", default=[107, 239])
    p.add_argument("--scenes", choices=["diffuse", "vndf"], nargs="+", default=["diffuse", "vndf"])
    p.add_argument("--repeats", type=int, default=7)
    args = p.parse_args()
    if args.repeats < 1 or args.repeats % 2 != 1 or min(args.sizes + args.spp) < 1:
        p.error("positive sizes/spp and odd repeats required")
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(args.dxc.resolve()), "-T", "cs_6_5", "-E", "main", "-O3",
                    "-D", "RT_FORMULA=7", "-Fo", str(build / "pathtrace.dxil.17"),
                    str(ROOT / "shaders/pathtrace.hlsl")], check=True)
    sources = {
        "diffuse": (ROOT / "scenes/cornell.rt").read_text(encoding="utf-8-sig"),
        "vndf": (ROOT / "scenes/rough.rt").read_text(encoding="utf-8-sig").replace(
            "ggxauto", "ggx:v").replace("0.53", "0.125"),
    }
    rows = []
    for name in args.scenes:
        for size in args.sizes:
            scene = out / f"{name}-{size}.rt"
            scene.write_text(re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {size} {size}",
                                    sources[name], count=1), encoding="utf-8")
            for spp in args.spp:
                for seed in args.seeds:
                    image = out / "render.pfm"

                    def render(variant=None):
                        cmd = [str(build / "rt_dxr.exe"), str(scene), str(image),
                               str(spp), str(seed), "6", "--camera-strata"]
                        if variant:
                            cmd += ["--formula", str(variant), "--resident", str(args.repeats)]
                        start = time.perf_counter()
                        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                        wall = (time.perf_counter() - start) * 1000
                        meta = json.loads(Path(str(image) + ".json").read_text())
                        return read_pfm(image).astype(float), meta, wall

                    base, base_meta, base_wall = render()
                    order = [15, 17]
                    random.Random(seed + size + spp).shuffle(order)
                    for variant in order:
                        img, meta, wall = render(variant)
                        if not np.isfinite(img).all() or img.min() < 0:
                            raise AssertionError("invalid image")
                        row = dict(scene=name, size=size, spp=spp, seed=seed, variant=variant,
                                   adapter=meta["adapter"], order=order, relative_delta=float(
                                       np.linalg.norm(img-base)/np.linalg.norm(base)),
                                   peak_delta=float(np.max(np.abs(img-base))),
                                   generic_gpu_ms=[x[0] for x in meta["baseline_ms"]],
                                   variant_gpu_ms=[x[0] for x in meta["resident_ms"]],
                                   generic_submit_wall_ms=[x[1] for x in meta["baseline_ms"]],
                                   variant_submit_wall_ms=[x[1] for x in meta["resident_ms"]],
                                   process_ms=wall, generic_process_ms=base_wall,
                                   pso_ms=meta["pso_ms"], as_ms=meta["gpu_as_build_ms"],
                                   initial_dispatch_ms=meta["gpu_dispatch_ms"],
                                   generic_as_ms=base_meta["gpu_as_build_ms"],
                                   rays_equal=all(meta[k] == base_meta[k] for k in
                                       ("bounce_rays", "shadow_rays", "zero_skipped", "bounded_skipped")))
                        rows.append(row)
                        (out / "results.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
                    print(name, size, spp, seed, "done", flush=True)
    for name in args.scenes:
        for size in args.sizes:
            for spp in args.spp:
                for v in (15, 17):
                    group = [r for r in rows if (r["scene"], r["size"], r["spp"], r["variant"]) ==
                             (name, size, spp, v)]
                    ratios = [a/b for r in group for a,b in zip(r["variant_gpu_ms"],r["generic_gpu_ms"])]
                    walls = [a/b for r in group for a,b in zip(r["variant_submit_wall_ms"],r["generic_submit_wall_ms"])]
                    print(name, size, spp, v, "GPU ratio", round(statistics.median(ratios), 4),
                          "submit wall ratio", round(statistics.median(walls), 4), flush=True)


if __name__ == "__main__":
    main()
