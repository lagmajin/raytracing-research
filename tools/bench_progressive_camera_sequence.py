"""Compare independent IID, frame-shared jitter, and temporal Sobol batches."""
import argparse
import json
import pathlib
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def run_progressive(exe, scene, out_dir, passes, base_seed, depth, sampler):
    command = [sys.executable, str(ROOT / "tools" / "progressive.py"), str(scene),
               "--exe", str(exe), "--output-dir", str(out_dir), "--batches", str(passes),
               "--spp", "1", "--seed", str(base_seed), "--depth", str(depth)]
    if sampler != "iid":
        command += ["--camera-sampler", sampler]
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True)
    process_ms = (time.perf_counter() - start) * 1000
    if result.returncode:
        raise RuntimeError(f"{command}: {result.stdout}\n{result.stderr}")
    manifest = json.loads((out_dir / ".progressive.json").read_text(encoding="utf-8"))
    render_ms = sum(json.loads((out_dir / entry["part"]).with_suffix(".pfm.json")
                               .read_text(encoding="utf-8"))["render_ms"]
                    for entry in manifest["completed"])
    return read_pfm(out_dir / "preview.pfm"), {"render_ms_sum": render_ms,
                                                  "process_ms": process_ms,
                                                  "completed_batches": len(manifest["completed"])}


def run_reference(exe, scene, out_dir, spp, seed, depth):
    image = out_dir / "iid-reference.pfm"
    command = [str(exe), str(scene), str(image), str(spp), str(seed), str(depth),
               "--camera-iid", "--workers", "1"]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"{command}: {result.stdout}\n{result.stderr}")
    metadata = json.loads(pathlib.Path(str(image) + ".json").read_text(encoding="utf-8"))
    return read_pfm(image), metadata


def make_edge_scene(path, thin=False):
    if thin:
        body = "triangle white -0.09 -0.8 0 0.18 0 0 0 1.6 0\n"
    else:
        body = "quad white -2 -0.0517767 0 4 0 0 0 3 0\n"
    path.write_text("size 32 32\n"
                    "camera 0 0 4 0 0 0 0 1 0 45\n"
                    "material white light 1 1 1\n" + body, encoding="ascii")
    return path


def compare(exe, root, name, scene, depth, passes, reference_spp, seed, repeats):
    reference, ref_meta = run_reference(exe, scene, root / name, reference_spp, seed + 10000, depth)
    images, timing_samples, errors = {}, {}, {}
    samplers = ("iid", "shared-jitter", "shared-jitter-raster", "shared-sobol", "shared-sobol-raster")
    timing_samples = {sampler: [] for sampler in samplers}
    for repeat in range(repeats):
        ordered = list(samplers)
        shift = repeat % len(ordered)
        ordered = ordered[shift:] + ordered[:shift]
        for sampler in ordered:
            image, timing = run_progressive(exe, scene, root / f"{name}-{sampler}-{repeat}", passes,
                                            seed, depth, sampler)
            if sampler not in images:
                images[sampler] = image
            else:
                np.testing.assert_array_equal(images[sampler], image,
                                              err_msg=f"{name}: {sampler} changed between repeats")
            timing_samples[sampler].append(timing)
    for sampler in samplers:
        error = images[sampler] - reference
        errors[sampler] = {"rmse": float(np.sqrt(np.mean(error * error))),
                           "mae": float(np.mean(np.abs(error))),
                           "max_abs": float(np.max(np.abs(error)))}
    np.testing.assert_array_equal(images["shared-jitter"], images["shared-jitter-raster"])
    np.testing.assert_array_equal(images["shared-sobol"], images["shared-sobol-raster"])
    timings = {sampler: {"median_render_ms_sum": float(np.median(
                            [item["render_ms_sum"] for item in values])),
                         "median_process_ms": float(np.median([item["process_ms"] for item in values])),
                         "samples": values}
                for sampler, values in timing_samples.items()}
    return {"name": name, "depth": depth, "passes": passes, "repeats": repeats,
            "reference_spp": reference_spp, "reference_render_ms": ref_meta["render_ms"],
            "timings": timings, "errors": errors,
            "jitter_raster_exact": True, "sobol_raster_exact": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_render", type=pathlib.Path)
    parser.add_argument("--passes", type=int, default=16)
    parser.add_argument("--reference-spp", type=int, default=256)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seeds", type=int, nargs="+", default=[5100, 7301, 9827],
                        help="base seeds; each sampler uses the same path RNG seed range per base seed")
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()
    if args.passes < 2 or args.passes > 8388608 or args.reference_spp < args.passes or args.repeats < 2:
        parser.error("passes must be 2..2^23, reference-spp >= passes, and repeats >= 2")
    if len(set(args.seeds)) != len(args.seeds) or any(seed < 0 or seed + args.passes > 0xFFFFFFFFFFFFFFFF for seed in args.seeds):
        parser.error("seeds must be distinct non-negative uint64 values with room for all batches")
    exe = args.rt_render.resolve()
    if not exe.is_file():
        parser.error(f"renderer does not exist: {exe}")
    with tempfile.TemporaryDirectory(prefix="progressive-camera-sequence-") as temp:
        root = pathlib.Path(temp)
        edge = make_edge_scene(root / "edge.rt")
        thin = make_edge_scene(root / "thin.rt", thin=True)
        cases = [("high-contrast-edge", edge, 1), ("thin-triangle", thin, 1),
                 ("cornell", ROOT / "scenes" / "cornell.rt", 4)]
        results = []
        for seed in args.seeds:
            seeded_cases = [compare(exe, root, f"{name}-seed-{seed}", scene, depth, args.passes,
                                    args.reference_spp, seed, args.repeats)
                            for name, scene, depth in cases]
            results.append({"base_seed": seed, "cases": seeded_cases})
        try:
            renderer_label = str(exe.relative_to(ROOT))
        except ValueError:
            renderer_label = exe.name
        report = {"version": 2, "renderer": renderer_label, "spp": args.passes,
                  "reference_spp": args.reference_spp, "base_seeds": args.seeds,
                  "repeats": args.repeats,
                  "sequence": "shared Sobol 2D, index=batch, key=base seed",
                  "results": results}
        data = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(data, encoding="utf-8")
        else:
            print(data)


if __name__ == "__main__":
    raise SystemExit(main())
