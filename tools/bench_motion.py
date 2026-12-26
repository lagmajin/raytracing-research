"""Compare translation-only BVH8 updates and the following draw on identical CPU paths."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import random
from statistics import median
import subprocess

import numpy as np

from bench_core import pin
from core_scenes import write_scene
from reference import read_pfm

POLICIES = ["rebuild", "full", "refit", "auto", "sweep", "reuse", "samples"]
FLAGS = "--single8 --interval8 --guard-faces --stream-pack --sah-sparse --camera-strata --workers 1".split()
# scene, grid edge, primitive count per cell, span arrangement, amplitude
CASES = {
    "one": ("grid", 30, 1, "one", .018),
    "row": ("grid", 30, 1, "row", .03),
    "local": ("mesh", 96, 2, "row", .008),
    "large": ("large", 224, 2, "row", .008),
    "spread": ("mesh", 96, 2, "spread", .008),
    "all": ("mesh", 96, 2, "all", .055),
    "split": ("mesh", 96, 2, "split", .52),
    "hold": ("mesh", 96, 2, "hold", .008),
}


def motion(case, frames):
    scene, n, k, kind, amplitude = CASES[case]
    spans = {"one": [(n*n//2, 1)], "row": [(n*(n//2), n)],
             "spread": [(i*n + i*37 % n, 1) for i in range(n)],
             "all": [(0, n*n)], "split": [(i*n, n) for i in range(0, n, 2)],
             "hold": [(n*(n//2), n)]}[kind]
    lines = []
    for i in range(frames):
        # The six quads of the room precede the motion grid.
        step = i//3 if kind == "hold" else i
        y = amplitude*(.5+.5*math.sin(.56*step+.17))
        lines.append("  ".join(f"{6+first*k} {count*k} 0 {y:.14g} 0" for first, count in spans))
    return "\n".join(lines)+"\n"


def trial(args, scene, edits, prefix, seed, policy):
    cmd = [args.exe, scene, prefix, str(args.spp), str(seed), str(args.depth),
           *FLAGS, "--motion", edits, policy]
    if args.reseed:
        cmd.append("--motion-reseed")
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    meta = json.loads(prefix.with_suffix(".json").read_text())
    frames = meta["frames"]
    if len(frames) != args.frames or meta["policy"] != policy:
        raise ValueError("incomplete sequence")
    pixels = np.stack([read_pfm(prefix.parent/f"{prefix.name}.{i:04d}.pfm")
                       for i in range(args.frames)])
    if not np.isfinite(pixels).all() or pixels.max() <= 0:
        raise ValueError("invalid frames")
    row = {k: meta[k] for k in ["initial_build_ms", "index_ms", "prepare_ms", "original_bytes", "cache_bytes", "envelope_scratch_bytes"]}
    for k in ("changed", "visited", "nodes", "primitive_bounds", "rewritten", "node_visits",
              "primitive_tests", "primary", "bounce", "shadow", "active_pixels", "reused_pixels", "reused_samples", "expand_ms", "update_ms", "draw_ms", "write_ms"):
        row[k] = sum(f[k] for f in frames)/len(frames)
    row["rebuilds"] = sum(f["rebuilt"] for f in frames)
    row["full_passes"] = sum(f["full_pass"] for f in frames)
    for k in ("index_bytes", "edits_bytes", "area_ratio"):
        row["max_"+k] = max(f[k] for f in frames)
    row["frame_ms"] = row["expand_ms"] + row["update_ms"] + row["draw_ms"]
    row["amortized_ms"] = row["frame_ms"] + sum(row[k] for k in
        ("initial_build_ms", "index_ms", "prepare_ms"))/len(frames)
    return row, pixels


def run(args):
    pin(args.cpu)
    root = args.output
    root.mkdir(parents=True, exist_ok=True)
    config = {k: v for k, v in vars(args).items() if k not in ["exe", "output"]}
    report = dict(config=config, flags=FLAGS, renderer_sha256=sha256(args.exe.read_bytes()).hexdigest(), cases={})
    for case in args.cases:
        scene = write_scene(root, CASES[case][0], args.width)
        edits = root/(case+".txt")
        edits.write_text(motion(case, args.frames), newline="\n")
        samples = {p: [] for p in POLICIES}
        mismatches = []
        for seed in args.seeds:
            order = POLICIES.copy()
            random.Random(seed).shuffle(order)
            images = {}
            for p in order:
                m, images[p] = trial(args, scene, edits, root/"last", seed, p)
                samples[p].append(m)
            for p in POLICIES[1:]:
                base = images["rebuild"]
                if not np.array_equal(base.view("<u4"), images[p].view("<u4")):
                    diff = abs(base.astype(float)-images[p])
                    mismatches.append(dict(method=p, seed=seed, components=int(np.count_nonzero(diff)),
                                           max_abs=float(diff.max()),
                                           frames=np.flatnonzero(diff.any(axis=(1, 2, 3))).tolist()))
            for method in ("reuse", "samples"):
                if not np.array_equal(images["sweep"].view(np.uint64), images[method].view(np.uint64)):
                    raise ValueError(f"{method} differs from the uncached swept reference")
            if not np.array_equal(images["full"], images["refit"]):
                raise ValueError("partial refit differs from the fixed-topology full reference")
        results = {}
        for p, values in samples.items():
            result = {k: round(median(v[k] for v in values), 8) for k in values[0]}
            for k in ("update_ms", "frame_ms", "amortized_ms"):
                result["samples_"+k] = [round(v[k], 8) for v in values]
                result["wins_"+k] = sum(v[k] < b[k] for v, b in zip(values, samples["rebuild"]))
            results[p] = result
            print(case, p, *(round(result[k], 6) for k in ("update_ms", "draw_ms", "frame_ms")),
                  result["rebuilds"], "mismatches", sum(v["method"] == p for v in mismatches), flush=True)
        report["cases"][case] = dict(scene=CASES[case][0], methods=results, mismatches=mismatches)
        (root/"motion.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", newline="\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exe", type=Path, default=Path("build/rt_render.exe"))
    ap.add_argument("--output", type=Path, default=Path("out/core-build/motion"))
    ap.add_argument("--cpu", type=int)
    ap.add_argument("--width", type=int, default=48)
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--spp", type=int, default=4)
    ap.add_argument("--frames", type=int, default=12)
    ap.add_argument("--reseed", action="store_true")
    ap.add_argument("--seeds", type=int, nargs="+", default=[17011+61*i for i in range(7)])
    ap.add_argument("--cases", choices=CASES, nargs="+", default=list(CASES))
    options = ap.parse_args()
    if options.frames < 2 or len(set(options.seeds)) != len(options.seeds):
        ap.error("expected at least two frames and unique seeds")
    run(options)
