"""Measure hair and tree specializations independently and together."""
import argparse
import hashlib
import os
import sys
import numpy as np
import json
from pathlib import Path
import re
from statistics import median
import tempfile
from studio_service import Studio


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from pfm import read_pfm


def measure(args, flags, path, local=None):
    os.environ.pop("RT_STUDIO_LOCAL", None)
    if local:
        os.environ["RT_STUDIO_LOCAL"] = local
    with tempfile.TemporaryFile() as log:
        try:
            with Studio(args.api, args.scene, path, variants=flags, log=log) as studio:
                studio.render()
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                traces = [studio.trace() for _ in range(args.count)]
                times = [row["gpu_ms"] for row in traces]
                if not all(0 < t < 1e6 for t in times):
                    raise ValueError(times)
        finally:
            log.seek(0)
            data = log.read().decode(errors="replace")
            if not data or "studio_variants=" not in data:
                print(data[-900:], file=sys.stderr)
    observed = re.findall(r"studio_variants=([01],[01],[01])", data)
    expected = ",".join(str(int(k in flags)) for k in ("FIBER","LINKS","BOUNCE"))
    if observed != [expected]:
        raise RuntimeError((observed, expected))
    if local and re.findall(r"studio_local=(\w+)", data) != [local]:
        raise RuntimeError(("fallback", local))
    stages = []
    if args.stages:
        stages = [[float(t) for t in line.split(",")] for line in
                  re.findall(r"studio_stages_ms=([0-9.,e+-]+)", data)][-args.count:]
        if args.api=="dxr":
            stages = [[row[key] for key in ("intersect_ms","material_ms","shadow_ms")] for row in traces]
        if len(stages)!=args.count or any(len(row)!=3 or min(row)<=0 for row in stages):
            raise ValueError((stages, data[-350:]))
    creation = re.findall(r"studio_pso_ms=(\d+),([0-9.e+-]+)", data)
    if args.pso and [int(i) for i, _ in creation] != list(range(4 if "BOUNCE" in flags else 2)):
        raise ValueError(("pipeline count",creation))
    usage = [int(n) for n in re.findall(r"studio_budget=complete local=(\d+)", data)]
    return dict(api=args.api, flags=flags, state_bytes=int(studio.ready.get("state_bytes",0)),
                local_usage_bytes=usage[-args.count:], stages_ms=stages, pso_ms=[float(ms) for _,ms in creation], local=local, variants=expected, startup_ms=studio.ready["startup_ms"],
                sha256=digest, samples_ms=times, median_ms=median(times))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("api", choices=["dxr","vulkan"])
    parser.add_argument("scene", type=Path)
    parser.add_argument("--count", type=int, default=7)
    parser.add_argument("--local", nargs="+", choices=["64","bfs","root","top2","top3","secondary","compact","range","tile32","tile64","late","projected","direction","light","endpoint","branch","32","128"])
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--stages", action="store_true")
    parser.add_argument("--pso", action="store_true", help="require PSO timing from the renderer")
    parser.add_argument("--depth", action="store_true", help="compare generic and depth-specific shaders")
    parser.add_argument("--reference-spp", type=int, help="render an adaptive reference in the default layout")
    args = parser.parse_args()
    if args.depth and args.local:
        parser.error("use either --depth or --local")
    if args.pso:
        args.stages = True
    if args.stages:
        os.environ.update(RT_STUDIO_STAGES="1", RT_STUDIO_TIMING="1")
    modes = [(), ("FIBER",), ("FIBER","LINKS"), ("LINKS",)]
    if args.depth:
        modes = [(), ("BOUNCE",)]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/"probe.pfm"
        if args.local:
            modes = args.local
            if modes[0] != "64":
                parser.error("start with local reference 64")
        reference = None
        if args.reference_spp:
            os.environ.pop("RT_STUDIO_LOCAL", None)
            with Studio(args.api, args.scene, path, spp=args.reference_spp) as studio:
                studio.render()
            reference = read_pfm(path)
        baseline = None
        for mode in modes if args.once else modes + modes[::-1]:
            row = measure(args, () if args.local else mode, path, mode if args.local else None)
            rgb = read_pfm(path)
            if baseline is None:
                baseline = rgb
            if reference is not None:
                row.update(reference_spp=args.reference_spp, reference_mse=float(np.mean((rgb-reference)**2)),
                           reference_sha256=hashlib.sha256(reference.tobytes()).hexdigest())
            error = abs(rgb - baseline)
            row.update(rmse=float(np.sqrt(np.mean(error**2))), maximum=float(error.max()),
                       changed=int(np.count_nonzero(error.max(axis=2))))
            print(json.dumps(row, allow_nan=False), flush=True)
