"""Create an equal-mean per-pixel budget from two pilot renders, then render CPU/DXR."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def make_budget(a, b, mean, minimum, maximum, tile):
    if not all(isinstance(value, (int, np.integer)) for value in (mean, minimum, maximum, tile)):
        raise ValueError("mean, minimum, maximum, and tile must be integers")
    if tile < 1 or minimum < 1 or maximum < minimum or maximum > 255:
        raise ValueError("tile and spp bounds must fit the uint8 budget format (1..255 spp)")
    if mean < minimum or mean > maximum:
        raise ValueError("mean spp is not representable by this tile budget")
    if a.shape != b.shape or a.ndim != 3 or a.shape[2] != 3:
        raise ValueError("pilot images must have matching RGB dimensions")
    if not np.isfinite(a).all() or not np.isfinite(b).all():
        raise ValueError("pilot images must be finite")
    h, w, _ = a.shape
    if h % tile or w % tile:
        raise ValueError("image dimensions must be multiples of tile size")
    score = np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2, axis=2)
    blocks = score.reshape(h // tile, tile, w // tile, tile).mean(axis=(1, 3))
    lo, hi = minimum, maximum
    if hi < lo:
        raise ValueError("invalid mean/min/max for tile size")
    counts = np.full(blocks.size, minimum, dtype=np.int64)
    # A local blend makes adjacent high-difference tiles rank slightly above
    # equally noisy isolated tiles. This is only a spatial heuristic: it is
    # not a variance estimate and does not change the exact total budget.
    padded = np.pad(blocks, 1, mode="edge")
    neighborhood = sum(
        padded[dy:dy + blocks.shape[0], dx:dx + blocks.shape[1]]
        for dy in range(3) for dx in range(3)
    ) / 9.0
    ranked = 0.75 * blocks + 0.25 * neighborhood
    flat = ranked.ravel()
    order = np.argsort(flat, kind="stable")
    target = mean * blocks.size
    quantum = 1
    current = int(counts.sum())
    low, high = 0, len(order) - 1
    for idx in order[::-1]:
        if current >= target:
            break
        step = min(hi-counts[idx], target-current)
        counts[idx] += step
        current += step
    if current != target:
        raise ValueError("mean spp is not representable by this tile budget")
    tile_map = counts.reshape(blocks.shape)
    return tile_map.repeat(tile, 0).repeat(tile, 1).astype(np.uint8)


def run(command):
    subprocess.run([str(x) for x in command], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("scene", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--backend", choices=("cpu", "dxr"), default="cpu")
    p.add_argument("--renderer", type=Path)
    p.add_argument("--spp", type=int, default=8, help="target mean spp and fallback low/high spp")
    p.add_argument("--pilot-spp", type=int, default=4)
    p.add_argument("--pilot-seeds", type=int, nargs=2, default=(91001, 91003))
    p.add_argument("--seed", type=int, default=92011)
    p.add_argument("--depth", type=int, default=6)
    p.add_argument("--min-spp", type=int, default=2)
    p.add_argument("--max-spp", type=int, default=14)
    p.add_argument("--tile", type=int, default=1)
    args = p.parse_args()
    if min(args.spp, args.pilot_spp, args.depth, args.min_spp, args.max_spp, args.tile) < 1:
        p.error("sample counts, depth, and tile must be positive")
    if args.max_spp > 255 or args.spp > 255:
        p.error("spp budgets must fit the renderer's uint8 per-pixel budget (maximum 255)")
    if args.min_spp > args.max_spp or not args.min_spp <= args.spp <= args.max_spp:
        p.error("require min-spp <= spp <= max-spp")
    renderer = (args.renderer or ROOT / "build" / ("rt_dxr.exe" if args.backend == "dxr" else "rt_render.exe")).resolve(strict=True)
    scene = args.scene.resolve(strict=True)
    output = args.output.resolve()
    if output.exists():
        p.error("output already exists")
    output.parent.mkdir(parents=True, exist_ok=True)
    prefix = output.with_name(output.stem + ".adaptive")
    budget_path = Path(str(prefix) + ".budget.raw")
    pilot_paths = [Path(str(prefix) + f".pilot{i}.pfm") for i in range(2)]
    if budget_path.exists() or any(path.exists() for path in pilot_paths):
        p.error("adaptive work files already exist")
    for i, seed in enumerate(args.pilot_seeds):
        run([renderer, scene, pilot_paths[i], args.pilot_spp, seed, args.depth])
    a, b = (read_pfm(path) for path in pilot_paths)
    budget = make_budget(a, b, args.spp, args.min_spp, args.max_spp, args.tile)
    budget.tofile(budget_path)
    flags = ["--sample-budget", budget_path, "--camera-sobol", "--path-sobol"]
    flags += ["--guard-cv"]
    run([renderer, scene, output, args.spp, args.seed, args.depth, *flags])
    report = {
        "backend": args.backend, "scene": str(scene), "output": str(output),
        "renderer_sha256": hashlib.sha256(renderer.read_bytes()).hexdigest(),
        "pilot_seeds": list(args.pilot_seeds), "pilot_spp": args.pilot_spp,
        "render_seed": args.seed, "mean_spp": args.spp,
        "minimum_spp": int(budget.min()), "maximum_spp": int(budget.max()),
        "tile": args.tile, "budget": str(budget_path),
        "budget_sha256": hashlib.sha256(budget_path.read_bytes()).hexdigest(),
        "pilot_difference_is_heuristic": True,
        "limitations": "Two-seed pilot difference is a noise heuristic, not a calibrated variance estimate. CPU budget mode uses guard CV and Sobol and therefore is not equivalent to ordinary IID rendering."
    }
    Path(str(output) + ".adaptive.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
