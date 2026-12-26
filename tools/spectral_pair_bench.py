"""Measure the same two lights using separate renders and one shared geometric path."""
import argparse
import json
from pathlib import Path
import random
import subprocess
from time import perf_counter

import numpy as np

from reference import read_pfm


def run(args, folder, variant, seed):
    stem = folder / f"{args.backend}-{seed}-{variant}.pfm"
    app = args.build / ("rt_render" if args.backend == "cpu" else "rt_dxr")
    tables = [str(args.out/f"{lamp}-{args.rule}.txt") for lamp in ("broad", "narrow")]
    cmd = [str(app.resolve()), str(args.out/"room.rt"), str(stem), str(args.spp),
           str(seed), str(args.depth)]
    if getattr(args, "camera_iid", False):
        cmd.append("--camera-iid")
    if args.backend == "cpu":
        cmd.extend(["--workers", str(args.workers)])
    if args.resident:
        cmd.extend(["--resident", str(args.resident)])
    if variant == "pair":
        cmd.extend(["--spectral-pair", *tables])
    else:
        cmd.extend(["--spectral-table", tables[0 if variant == "a" else 1]])
    start = perf_counter()
    subprocess.run(cmd, stdout=subprocess.DEVNULL, check=True)
    process_ms = (perf_counter()-start)*1000
    stats = json.loads(Path(str(stem)+".json").read_text(encoding="utf-8"))
    if stats.get("color_space") != "XYZ" or (variant == "pair") != ("spectral_pair_samples" in stats):
        raise ValueError("incorrect renderer mode")
    clock = stats["render_ms" if args.backend == "cpu" else "gpu_dispatch_ms"]
    resident = np.array(stats["resident_ms"])
    if args.resident:
        clock = float(np.median(resident[:, 0] if args.backend == "dxr" else resident))
    timing = {"process_ms": process_ms, "render_ms": clock,
              "table_ms": stats["spectral_build_ms"], "resident_ms": resident.tolist()}
    images = [read_pfm(stem)]
    if variant == "pair":
        images.append(read_pfm(str(stem)+".second.pfm"))
    return timing, images


def measure(args):
    folder = args.out / f"pair-{args.backend}-d{args.depth}-{args.spp}-r{args.resident}-{args.rule}"
    if args.camera_iid:
        folder = folder.with_name(folder.name+"-iid")
    folder.mkdir(parents=True, exist_ok=True)
    rng = random.Random(9821)
    results = []
    for seed in args.seeds:
        order = ["a", "b", "pair"]
        rng.shuffle(order)
        record = {"seed": seed, "order": order}
        images = {}
        for variant in order:
            record[variant], images[variant] = run(args, folder, variant, seed)
        for i, variant in enumerate(("a", "b")):
            expected = images[variant][0]
            delta = images["pair"][i] - expected
            relative = float(np.linalg.norm(delta) / np.linalg.norm(expected))
            error = float(np.max(np.abs(delta)))
            if not (relative < 1.e-6 and error < 4.e-6):
                raise AssertionError(f"{variant} pair mismatch {relative:g} / {error:g}")
            record[variant].update(relative=relative, max_abs=error)
        for key in ("render_ms", "process_ms"):
            record[key+"_ratio"] = record["pair"][key] / (record["a"][key]+record["b"][key])
        print(f"seed {seed} render ratio {record['render_ms_ratio']:.4f},"
              f" process ratio {record['process_ms_ratio']:.4f}", flush=True)
        results.append(record)

    summary = {"parameters": {k: str(v) if isinstance(v, Path) else v for k,v in vars(args).items()}}
    for key in ("render_ms", "process_ms", "table_ms"):
        separate = np.array([r["a"][key]+r["b"][key] for r in results])
        together = np.array([r["pair"][key] for r in results])
        ratios = together/separate
        summary[key] = {"separate": float(np.median(separate)), "pair": float(np.median(together)),
                        "median_ratio": float(np.median(ratios)), "min_ratio": float(ratios.min()),
                        "max_ratio": float(ratios.max())}
    summary["max_abs"] = max(r[k]["max_abs"] for r in results for k in ("a", "b"))
    summary["max_relative"] = max(r[k]["relative"] for r in results for k in ("a", "b"))
    (folder/"results.json").write_text(json.dumps({"summary": summary, "runs": results}, indent=2),
                                       encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--backend", choices=["cpu", "dxr"], default="dxr")
    parser.add_argument("--spp", type=int, default=128)
    parser.add_argument("--seeds", type=int, nargs="+", default=[113, 151, 199, 251, 307])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--resident", type=int, default=0)
    parser.add_argument("--rule", default="full")
    parser.add_argument("--camera-iid", action="store_true",
                        help="reseed each sample for matches even with zero reflectance")
    measure(parser.parse_args())
