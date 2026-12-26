"""Render matching random paths in RGB, positive reduced rules and the full XYZ table."""
import argparse
import json
from pathlib import Path
import random
import subprocess
from time import perf_counter

import numpy as np

from reference import read_pfm
from spectral_data import RGB_TO_XYZ
from spectral_metrics import compare
from spectral_scene import patch_masks, SOURCES


def render(build, root, folder, backend, depth, source, rule, spp, seed, workers, resident=0):
    label = f"{backend}-d{depth}-{source}-{rule}-{spp}-{seed}"
    image = folder / (label + ".pfm")
    exe = build / ("rt_render" if backend == "cpu" else "rt_dxr")
    cmd = [str(exe.resolve()), str(root/"room.rt"), str(image), str(spp), str(seed), str(depth)]
    if backend == "cpu":
        cmd += ["--workers", str(workers)]
    if rule != "rgb":
        cmd += ["--spectral-table", str(root / f"{source}-{rule}.txt")]
    if resident:
        cmd += ["--resident", str(resident)]
    begin = perf_counter()
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    wall = (perf_counter()-begin)*1000
    stats = json.loads(Path(str(image)+".json").read_text(encoding="utf-8"))
    pixels = read_pfm(image)
    if rule == "rgb":
        pixels = pixels @ RGB_TO_XYZ.T
    elif stats.get("color_space") != "XYZ":
        raise RuntimeError("renderer did not use the spectral table")
    if not np.isfinite(pixels).all() or pixels.max() <= 0:
        raise RuntimeError("invalid radiance")
    timing = stats["render_ms" if backend == "cpu" else "gpu_dispatch_ms"]
    record = {"backend": backend, "spp": spp, "seed": seed, "depth": depth,
              "source": source, "rule": rule, "wall_ms": wall, "render_ms": timing,
              "precompute_ms": stats.get("spectral_build_ms", 0.),
              "resident_ms": stats.get("resident_ms", []), "image": image.name}
    return pixels, record


def bench(args):
    folder = args.out / args.run
    folder.mkdir(parents=True, exist_ok=True)
    info = json.loads((args.out / "inputs.json").read_text(encoding="utf-8"))
    masks = patch_masks(info["size"])
    masks["patches"] = np.logical_or.reduce(list(masks.values()))
    order_rng = random.Random(1986)
    results = []
    commands = []
    for depth in args.depth:
        for backend in args.backend:
            for spp in args.spp:
                for seed in args.seeds:
                    commands.append((depth, backend, spp, seed))
    order_rng.shuffle(commands)
    for index, (depth, backend, spp, seed) in enumerate(commands):
        labels = [(source, rule) for source in args.lamp for rule in args.rules if rule != "rgb"]
        if "rgb" in args.rules:
            labels.append(("shared", "rgb"))
        order_rng.shuffle(labels)
        group = {}
        for source, rule in labels:
            image, record = render(args.build, args.out, folder, backend, depth, source,
                                   rule, spp, seed, args.workers, args.resident)
            group[source, rule] = image, record
        for source in args.lamp:
            target = read_pfm(args.out / f"mi-{source}-d{depth}.pfm")
            full = group.get((source, "full"))
            for rule in args.rules:
                image, rec = group["shared" if rule == "rgb" else source, rule]
                entry = dict(rec, source=source, reference=compare(image, target, masks))
                if full is not None:
                    entry["paired"] = compare(image, full[0], masks)
                results.append(entry)
        with (folder / "results.json").open("w", encoding="utf-8") as handle:
            json.dump(results, handle, indent=2)
        print(f"{index+1}/{len(commands)} {backend} depth {depth} spp {spp} seed {seed}"
              f" ({sum(record['wall_ms'] for _, record in group.values()):.0f} ms)", flush=True)
    return results


def summarize(results, folder):
    by_method = {}
    for row in results:
        key = (row["backend"], row["depth"], row["source"], row["rule"], row["spp"])
        by_method.setdefault(key, []).append(row)
    summary = []
    for (backend, depth, lamp, rule, spp), records in sorted(by_method.items()):
        def med(field):
            return float(np.median([r[field] for r in records]))

        def errors(field):
            return np.array([r[field]["patches"]["relative_rmse"] for r in records])

        e = errors("reference")
        item = {"backend": backend, "depth": depth, "source": lamp, "rule": rule,
                "spp": spp, "runs": len(e), "wall_ms": med("wall_ms"), "render_ms": med("render_ms"),
                "precompute_ms": med("precompute_ms"), "rms": float(np.sqrt(np.mean(e*e))),
                "minimum": float(e.min()), "maximum": float(e.max())}
        if "paired" in records[0]:
            paired = errors("paired")
            item["paired_rms"] = float(np.sqrt(np.mean(paired*paired)))
        summary.append(item)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/spectral"))
    parser.add_argument("--run", default="sweep")
    parser.add_argument("--build", type=Path, default=Path("build"))
    parser.add_argument("--backend", nargs="+", choices=["cpu", "dxr"], default=["cpu", "dxr"])
    parser.add_argument("--depth", type=int, nargs="+", default=[2, 6])
    parser.add_argument("--lamp", nargs="+", choices=list(SOURCES), default=["narrow"])
    parser.add_argument("--rules", nargs="+", default=["rgb", "full", "grid1", "fit1", "fit2"])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--resident", type=int, default=0)
    parser.add_argument("--spp", type=int, nargs="+", default=[32, 128, 512, 2048])
    parser.add_argument("--seeds", type=int, nargs="+", default=[11, 29, 71, 113])
    args = parser.parse_args()
    summarize(bench(args), args.out / args.run)
