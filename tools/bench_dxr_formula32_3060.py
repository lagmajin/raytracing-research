"""Test ratio-normalized power-heuristic weights on RTX 3060."""
import argparse
import json
import random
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
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-formula32")
    p.add_argument("--scenes", nargs="+", choices=["diffuse", "vndf", "mixed", "glass"],
                   default=["diffuse", "vndf", "mixed", "glass"])
    p.add_argument("--sizes", nargs="+", type=int, default=[64, 256])
    p.add_argument("--spp", type=int, default=16)
    p.add_argument("--seeds", nargs="+", type=int, default=[107, 239, 419])
    p.add_argument("--repeats", type=int, default=15)
    args = p.parse_args()
    if args.repeats < 1 or args.repeats % 2 != 1:
        p.error("repeats must be a positive odd number")
    build, out = args.build.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    read = lambda name: (ROOT / "scenes" / (name + ".rt")).read_text(encoding="utf-8-sig")
    sources = {
        "diffuse": read("cornell"),
        "vndf": read("rough").replace("ggxauto", "ggx:v").replace("0.53", "0.125"),
        "mixed": read("rough").replace("ggxauto", "ggx:mix"),
        "glass": read("specular"),
    }
    rows = []
    for name in args.scenes:
        for size in args.sizes:
            import re
            scene = out / f"{name}-{size}.rt"
            scene.write_text(re.sub(r"(?m)^size\s+\d+\s+\d+", f"size {size} {size}",
                                    sources[name], count=1), encoding="utf-8")
            for seed in args.seeds:
                image = out / "render.pfm"

                def run(variant=False):
                    cmd = [str(build / "rt_dxr.exe"), str(scene), str(image), str(args.spp),
                           str(seed), "6", "--camera-strata"]
                    if variant:
                        cmd += ["--formula", "32", "--resident", str(args.repeats)]
                    start = time.perf_counter()
                    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                    wall = (time.perf_counter()-start)*1000
                    meta = json.loads(Path(str(image)+".json").read_text())
                    return Path(image).read_bytes(), read_pfm(image).astype(float), meta, wall

                base_bytes, base, bm, base_wall = run(False)
                variant_bytes, image2, m, wall = run(True)
                delta = image2-base
                counts = ("bounce_rays", "shadow_rays", "zero_skipped", "bounded_skipped")
                rows.append(dict(scene=name, size=size, spp=args.spp, seed=seed,
                    adapter=m["adapter"], byte_equal=variant_bytes==base_bytes,
                    max_abs=float(np.max(np.abs(delta))),
                    relative_l2=float(np.linalg.norm(delta)/np.linalg.norm(base)),
                    ray_counts_equal=all(m[k]==bm[k] for k in counts),
                    process_ms=wall, generic_process_ms=base_wall, pso_ms=m["pso_ms"],
                    as_ms=m["gpu_as_build_ms"], shader_bytes=m["shader_bytes"],
                    generic_gpu_ms=[x[0] for x in m["baseline_ms"]],
                    variant_gpu_ms=[x[0] for x in m["resident_ms"]],
                    generic_submit_wall_ms=[x[1] for x in m["baseline_ms"]],
                    variant_submit_wall_ms=[x[1] for x in m["resident_ms"]]))
                (out/"results.json").write_text(json.dumps(rows,indent=1)+"\n")
            print(name,size,"done",flush=True)
    for name in args.scenes:
        for size in args.sizes:
            g=[r for r in rows if (r["scene"],r["size"])==(name,size)]
            ratios=[a/b for r in g for a,b in zip(r["variant_gpu_ms"],r["generic_gpu_ms"])]
            walls=[a/b for r in g for a,b in zip(r["variant_submit_wall_ms"],r["generic_submit_wall_ms"])]
            print(name,size,"ratio",round(statistics.median(ratios),4),
                  "wall",round(statistics.median(walls),4),
                  "byte matches",sum(r["byte_equal"] for r in g),"of",len(g),flush=True)


if __name__ == "__main__":
    main()
