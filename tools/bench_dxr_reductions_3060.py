"""Compare existing DXR formula variants and verified generated HLSL on hardware."""
import argparse
import json
import os
import random
import subprocess
import time
from pathlib import Path

import numpy as np
from simplify_dag import SIGNATURES, parse, run as simplify
from verify_vndf import verify
from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]


def prepare(build, dxc, out):
    out.mkdir(parents=True, exist_ok=True)
    data = simplify(json.loads((ROOT / "tools/transport_dag.json").read_text()))
    verify(data)
    bindings = {"area": ["c", "d"], "mis": ["p", "q"], "weight": ["G"]}
    lines = []
    for name, item in data.items():
        types = SIGNATURES[name]
        nodes = item["nodes"]
        parse(nodes, types)
        params = ", ".join(("float3 " if types[x] == "v" else "float ") + x for x in bindings[name])
        lines.append(f"float auto_{name}({params}) {{")
        names = []
        for i, node in enumerate(nodes):
            if isinstance(node, str):
                names.append(node)
            elif isinstance(node, int):
                names.append(str(node) + ".0")
            else:
                op, a, b = node[0], names[node[1]], names[node[-1]]
                expr = f"dot({a},{b})" if op == "dot" else f"1.0/{a}" if op == "inv" else a + {"mul": "*", "add": "+", "div": "/"}[op] + b
                lines.append(f"    float t{i}={expr};")
                names.append(f"t{i}")
        lines.append(f"    return {names[-1]};\n}}")
    lines.append("""
float safeMIS(float p,float q,float originalWeight) {
    if(p>=1e-12 && p<=1e12 && q>=0 && q<=1e12) return auto_mis(p,q);
    return originalWeight/p;
}
""")
    (out / "auto_transport.hlsli").write_text("\n".join(lines), encoding="utf-8")
    for variant in (16, 17):
        cmd = [str(dxc), "-T", "cs_6_5", "-E", "main", "-O3", "-I", str(out),
               "-D", "RT_FORMULA=7"]
        if variant == 16:
            cmd += ["-D", "RT_DAG=1"]
        subprocess.run(cmd + ["-Fo", str(build / f"pathtrace.dxil.{variant}"),
                              str(ROOT / "shaders/pathtrace.hlsl")], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--dxc", type=Path, default=ROOT / "out/dxc-v1.8.2505.1/sdk/bin/x64/dxc.exe")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-reductions")
    p.add_argument("--repeats", type=int, default=15)
    p.add_argument("--seeds", nargs="+", type=int, default=[107, 239, 419])
    p.add_argument("--variants", nargs="+", type=int, default=[1, 2, 4, 8, 15, 16, 17])
    p.add_argument("--scenes", nargs="+", default=["diffuse", "vndf", "mixed", "glass"])
    args = p.parse_args()
    if args.repeats < 1 or args.repeats % 2 != 1:
        p.error("repeats must be positive and odd")
    build, out, dxc = args.build.resolve(), args.out.resolve(), args.dxc.resolve()
    prepare(build, dxc, out)
    source = lambda name: (ROOT / "scenes" / (name + ".rt")).read_text(encoding="utf-8-sig")
    scenes = dict(diffuse=source("cornell"), glass=source("specular"),
                  vndf=source("rough").replace("ggxauto", "ggx:v").replace("0.53", "0.125"),
                  mixed=source("rough").replace("ggxauto", "ggx:mix"))
    exe = build / "rt_dxr.exe"
    rows = []

    def render(scene, seed, variant, repeats=0):
        image = out / "render.pfm"
        cmd = [str(exe), str(scene), str(image), "16", str(seed), "6", "--camera-strata"]
        if repeats:
            cmd += ["--resident", str(repeats), "--formula", str(variant)]
        start = time.perf_counter()
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        wall = (time.perf_counter() - start) * 1000
        meta = json.loads(Path(str(image) + ".json").read_text())
        return read_pfm(image).astype(float), meta, wall

    for name in args.scenes:
        scene = out / (name + ".rt")
        scene.write_text(scenes[name], encoding="utf-8")
        for seed in args.seeds:
            base, base_meta, base_wall = render(scene, seed, 0)
            variants = list(args.variants)
            random.Random(seed).shuffle(variants)
            for variant in variants:
                image, meta, wall = render(scene, seed, variant, args.repeats)
                assert np.isfinite(image).all() and image.min() >= 0
                delta = float(np.linalg.norm(image - base) / np.linalg.norm(base))
                peak = float(np.max(np.abs(image - base)))
                if delta > 1e-5:
                    raise AssertionError((name, seed, variant, delta, peak))
                rows.append(dict(scene=name, seed=seed, variant=variant, adapter=meta["adapter"],
                    relative_delta=delta, peak_delta=peak, process_ms=wall, generic_process_ms=base_wall,
                    pso_ms=meta["pso_ms"], as_ms=meta["gpu_as_build_ms"], initial_dispatch_ms=meta["gpu_dispatch_ms"],
                    generic_dispatch_ms=[x[0] for x in meta["baseline_ms"]],
                    variant_dispatch_ms=[x[0] for x in meta["resident_ms"]],
                    copy_wait_ms=meta.get("copy_wait_ms"), shader_bytes=meta["shader_bytes"],
                    ray_counts=[meta[k] for k in ("bounce_rays", "shadow_rays", "zero_skipped", "bounded_skipped")],
                    generic_ray_counts=[base_meta[k] for k in ("bounce_rays", "shadow_rays", "zero_skipped", "bounded_skipped")]))
                (out / "results.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
            print(name, seed, "done", flush=True)


if __name__ == "__main__":
    main()
