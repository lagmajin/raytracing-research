"""Compare conventional TLAS rebuild and in-place update on the same DXR stream."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import subprocess
import time

import numpy as np

POLICIES = ["rebuild", "allow", "update"]
# side length, moved rows, spread columns, frames to hold one transform
CASES = {"pair": (1, 1, False, 1), "small": (16, 1, False, 1),
         "row": (128, 1, False, 1), "spread": (128, 1, True, 1),
         "quarter": (128, 32, False, 1), "all": (128, 128, False, 1),
         "hold": (128, 1, False, 4), "large": (256, 1, False, 1)}


def experiment(args, scene, poses, seed, policy, case):
    side, rows, spread, hold = CASES[case]
    out = args.output / "motion.raw"
    cmd = [args.exe, scene, out, str(args.spp), str(seed), str(args.depth), "--no-stats",
           "--camera-strata", "--stream", poses, str(args.slots), "0", "--stream-tlas", policy]
    if args.sphere_projection:
        cmd.append("--sphere-projection")
    if side > 1:
        cmd += ["--sphere-grid", str(side), str(rows)]
        if spread:
            cmd += ["--spread"]
    start = time.perf_counter()
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    elapsed = (time.perf_counter() - start) * 1000
    data = json.loads(Path(str(out) + ".json").read_text())
    pixels = np.fromfile(out, dtype="<f4").reshape(args.frames, args.width, args.width, 4)
    if not np.isfinite(pixels).all() or pixels[:, :, :, :3].max() <= 0:
        raise ValueError("invalid stream image")
    if (data["moving_instances"] != side*rows or data["instances"] != side*side+1 or
            data["tlas_policy"] != policy or data.get("sphere_projection", False) != args.sphere_projection):
        raise ValueError("inconsistent instance counts or policy")
    measures = np.asarray(data["timings"])
    changed = np.asarray(data["tlas_changed"], dtype=bool)
    if not changed.any() or (hold > 1 and changed.all()):
        raise ValueError("missing expected motion or reuse")
    gpu = measures[:, :3].sum(axis=1)
    metrics = dict(as_ms=float(measures[changed, 0].mean()), trace_ms=float(measures[:, 1].mean()),
                   read_ms=float(measures[:, 2].mean()), frame_ms=float(gpu.mean()),
                   p95_ms=float(np.percentile(gpu, 95)), wall_per_frame_ms=data["wall_ms"]/args.frames,
                   changed=int(changed.sum()), written=sum(data["translations_written"]),
                   initial_as_ms=data["initial_as_ms"], process_ms=elapsed)
    for key in ["tlas_bytes", "stream_scratch_bytes", "descriptor_bytes"]:
        metrics[key] = data[key]
    return pixels, data["adapter"], metrics


def run(args):
    root = args.output
    root.mkdir(parents=True, exist_ok=True)
    room = Path("scenes/cornell.rt").read_text(encoding="utf-8")
    lines = [line for line in room.splitlines() if not line.startswith("sphere ")]
    room = "\n".join(lines).replace("size 64 64", f"size {args.width} {args.width}")
    report = dict(config={k: v for k, v in vars(args).items() if k not in ["exe", "output"]},
                  renderer_sha256=sha256(args.exe.read_bytes()).hexdigest(), cases={})
    for case in args.cases:
        side, rows, spread, hold = CASES[case]
        scene, poses = root / (case+".rt"), root / (case+".txt")
        radius = .3 if side == 1 else .64/side
        scene.write_text(room + f"\nsphere blue 0 1 0 {radius:.12g}\n", encoding="utf-8", newline="\n")
        shifts = [args.amplitude*math.sin((i//hold+.5)*.43) for i in range(args.frames)]
        poses.write_text("".join(f"0 {s:.9g}\n" for s in shifts), newline="\n")
        trials = {key: [] for key in POLICIES}
        mismatches = []
        for seed in args.seeds:
            images = {}
            order = POLICIES.copy()
            random.Random(seed).shuffle(order)
            for policy in order:
                image, adapter, row = experiment(args, scene, poses, seed, policy, case)
                if report.setdefault("adapter", adapter) != adapter:
                    raise ValueError("adapter changed")
                images[policy] = image
                trials[policy].append(row)
            base = images["rebuild"]
            for p in POLICIES[1:]:
                if np.array_equal(base.view("<u4"), images[p].view("<u4")):
                    continue
                diff = np.abs(base.astype(float)-images[p])
                mismatches.append(dict(seed=seed, method=p, count=int(np.count_nonzero(diff)),
                                       max_abs=float(diff.max()),
                                       frames=np.flatnonzero(diff.any(axis=(1, 2, 3))).tolist()))
        results = {}
        for p, values in trials.items():
            met = {k: round(float(np.median([r[k] for r in values])), 8) for k in values[0]}
            for key in ("as_ms", "frame_ms", "wall_per_frame_ms"):
                met["samples_"+key] = [round(r[key], 8) for r in values]
                met["wins_"+key] = sum(r[key] < b[key] for r, b in zip(values, trials["rebuild"]))
            results[p] = met
            print(case, p, *(round(met[k], 6) for k in ("as_ms", "frame_ms", "wall_per_frame_ms")),
                  "mismatches", sum(row["method"] == p for row in mismatches), flush=True)
        report["cases"][case] = dict(side=side, rows=rows, spread=spread, hold=hold,
                                    mismatches=mismatches, methods=results)
        (root / "tlas.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n", newline="\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exe", type=Path, default=Path("build/rt_dxr.exe"))
    ap.add_argument("--output", type=Path, default=Path("out/core-build/tlas"))
    ap.add_argument("--slots", type=int, default=3, choices=[1, 3])
    ap.add_argument("--width", type=int, default=96)
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--spp", type=int, default=4)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--cases", nargs="+", choices=CASES, default=list(CASES))
    ap.add_argument("--seeds", type=int, nargs="+", default=[19211+64*i for i in range(7)])
    ap.add_argument("--sphere-projection", action="store_true")
    ap.add_argument("--amplitude", type=float, default=.0625)
    args = ap.parse_args()
    if not (math.isfinite(args.amplitude) and args.amplitude > 0):
        ap.error("expected a positive finite motion amplitude")
    if not 8 <= args.frames <= 512 or len(set(args.seeds)) != len(args.seeds):
        ap.error("expected 8..512 frames and unique seeds")
    run(args)
