"""Paired fixed-path CPU and DXR geometry experiments. Run from the repo root."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import time

import numpy as np

from core_oracle import fingerprint, load_reference, relative
from core_scenes import write_scene
from reference import read_pfm

SEEDS = [1709, 1877, 2027, 2357, 2593, 2797, 3011, 3257, 3499]
AVX = "--sah --avx2 --compact8 --near-auto --reciprocal --cache-faces"
BASE = AVX + " --sphere4 full 3"
PATH = " --defer-hit --mask-children --cache-build"
ONE = AVX + PATH + " --leaf-size 1"
PACK = ONE + " --sah-pack 0"
STATIC = "--single8 --interval8 --guard-faces"
SUITES = {
    "construct": {"base": STATIC, "sparse": STATIC + " --sah-sparse",
                  "stream": STATIC + " --stream-pack",
                  "both": STATIC + " --sah-sparse --stream-pack"},
    "dxr": {"base": "", "compact": "--compact-faces",
            "indexed": "--compact-faces --index-vertices",
            "build": "--compact-faces --blas-policy build",
            "memory": "--compact-faces --blas-policy memory",
            "small": "--compact-faces --index-vertices --blas-policy memory",
            "mesh_only": "--compact-mesh", "build_only": "--blas-policy build"},
    "plain": {"default": "", "guard32": "--single8 --interval8 --guard-faces"},
    "binary": {"median": "", "sah": "--sah", "near": "--sah --binary-near",
               "inverse": "--sah --binary-near --reciprocal",
               "payload": "--sah --binary-near --reciprocal --defer-hit --cache-faces",
               "quantized": "--sah --binary-near --reciprocal --defer-hit --quantized-bvh"},
    "builder": {"base": BASE, "cached": BASE + " --cache-build",
                "longest": BASE + " --cache-build --sah-longest",
                "sweep": BASE + " --cache-build --sah-sweep 1048576",
                "hybrid": BASE + " --cache-build --sah-sweep 32",
                "stop": BASE + " --cache-build --sah-stop 1"},
    "leaf": {"base": BASE, **{f"leaf{i}": BASE + PATH + f" --leaf-size {i}" for i in (1, 2, 3, 4, 8)}},
    "walk": {"base": BASE, "mask": BASE + " --mask-children",
             "defer": BASE + " --defer-hit", "both": BASE + PATH, "one": ONE,
             "pack": PACK, "pack1": ONE + " --sah-pack 1", "interval": PACK + " --interval8"},
    "guard": {"base": BASE, "guard_full": BASE + " --guard-faces",
              "single": "--single8", "guard_single": "--single8 --guard-faces",
              "single32": "--single8 --interval8", "guard32": "--single8 --interval8 --guard-faces"},
    "cpu": {"base": BASE, "one": ONE, "pack": PACK, "interval": PACK + " --interval8",
            "single": "--single8", "single32": "--single8 --interval8"},
}
DXR_FIELDS = ("adapter geometry_ms triangle_upload_ms input_triangles input_vertices vertex_bytes "
              "index_bytes face_records triangle_blas_alloc_bytes sphere_blas_alloc_bytes gpu_as_build_ms "
              "triangle_blas_policy blas_policy "
              "gpu_dispatch_ms").split()
CPU_FIELDS = ("custom_build_ms build_ms node_count packed_count bvh_active_bytes reserved_bytes "
              "build_scratch_bytes sphere_bytes face_bytes bounds_evaluations bvh_leaves bvh_max_leaf "
              "pack_fallback pack_stack bin_candidates pair_cuts pack_plan_bytes pack_transitions "
              "box_tests primitive_tests primary_rays bounce_rays shadow_rays "
              "packed_groups packed_visits pruned_entries deferred_hits resolved_hits resolved_uvs "
              "interval_masks interval_fallback single_queries face_inside face_outside face_divided").split()


def pin(cpu):
    if cpu is None:
        return
    if os.name == "nt":
        if not 0 <= cpu < 64 or not ctypes.windll.kernel32.SetProcessAffinityMask(
                ctypes.c_void_p(-1), ctypes.c_size_t(1 << cpu)):
            raise ValueError(f"cannot pin benchmark to logical CPU {cpu}")
    else:
        os.sched_setaffinity(0, {cpu})


def draw(exe, scene, frame, spp, seed, depth, flags, resident, gpu, workers, camera="strata"):
    args = [exe, scene, frame, str(spp), str(seed), str(depth), "--camera-" + camera,
            "--resident", str(resident), *flags.split()]
    args.extend(["--no-stats"] if gpu else ["--workers", str(workers)])
    start = time.perf_counter()
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
    process_ms = 1000 * (time.perf_counter() - start)
    meta = json.loads(Path(str(frame) + ".json").read_text())
    samples = np.asarray(meta["resident_ms"])
    if len(samples) != resident:
        raise ValueError("unexpected resident sample count")
    steady = samples[:, 0] if gpu else samples
    data = {k: meta.get(k) for k in (DXR_FIELDS if gpu else CPU_FIELDS)}
    if gpu:
        data["submit_wait_ms"] = float(np.median(samples[:, 1]))
        data["input_bytes"] = data["vertex_bytes"] + data["index_bytes"]
    else:
        data["rays"] = sum(meta[k] for k in ("primary_rays", "bounce_rays", "shadow_rays"))
    data.update(process_ms=round(process_ms, 4), ms=float(np.median(steady)), resident_ms=steady.tolist())
    image = read_pfm(frame)
    if not np.isfinite(image).all():
        raise ValueError(f"non-finite result {args}")
    return data, image, fingerprint(frame)


def options():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("suite", choices=SUITES)
    ap.add_argument("--root", type=Path, default=Path("out/core"))
    ap.add_argument("--oracle", type=Path, default=Path("out/core/oracle"))
    ap.add_argument("--reference-spp", type=int, default=2048, help="0 for timing only")
    ap.add_argument("--width", type=int, default=96)
    ap.add_argument("--spp", type=int, default=4)
    ap.add_argument("--depth", type=int, default=5)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--cpu", type=int, help="pin this benchmark process and its children")
    ap.add_argument("--resident", type=int, default=5)
    ap.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    ap.add_argument("--scenes", nargs="+", default="room layers grid terrain scatter mixed mesh large".split())
    ap.add_argument("--methods", nargs="+")
    ap.add_argument("--label")
    ap.add_argument("--resume", action="store_true", help="reuse only complete blocks from an identical run")
    ap.add_argument("--exe", type=Path)
    ap.add_argument("--before", type=Path, help="also compare an archived renderer with base options")
    return ap.parse_args()


def run(args):
    for ids in (args.seeds, args.scenes):
        if len(ids) != len(set(ids)):
            raise ValueError("each scene and seed must occur only once")
    pin(args.cpu)
    gpu = args.suite == "dxr"
    default = "rt_dxr" if gpu else "rt_render"
    exe = args.exe or Path("build") / (default + (".exe" if os.name == "nt" else ""))
    variants = SUITES[args.suite]
    baseline = next(iter(variants))
    if args.methods:
        variants = {k: variants[k] for k in [baseline, *args.methods]}
    if args.before:
        variants = {**variants, "before": variants[baseline]}
    folder = args.root / (args.label or args.suite)
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "results.json"
    rows = []
    config = {k: v for k, v in vars(args).items() if k != "resume"}
    paths = {scene: write_scene(folder, scene, args.width) for scene in args.scenes}
    info = dict(config=config, variants=variants, host=platform.platform(),
                renderer=fingerprint(exe), before_renderer=fingerprint(args.before) if args.before else None,
                scene_hashes={name: fingerprint(path) for name, path in paths.items()},
                references={}, rows=rows)
    if args.resume:
        previous = json.loads(file.read_text())
        if any(previous.get(k) != json.loads(json.dumps(info[k], default=str))
               for k in ("config", "variants", "renderer", "before_renderer", "host", "scene_hashes")):
            raise ValueError("resume configuration mismatch")
        for name, recorded in previous["references"].items():
            _, ref_info = load_reference(args.oracle, name, paths[name], args.width, args.depth, args.reference_spp)
            if ref_info != recorded:
                raise ValueError(f"resume reference mismatch for {name}")
        rows.extend(previous["rows"])
    for scene, path in paths.items():
        if args.reference_spp:
            ref, source = load_reference(args.oracle, scene, path, args.width, args.depth, args.reference_spp)
            info["references"][scene] = source
        for seed in args.seeds:
            saved = [r["method"] for r in rows if r["scene"] == scene and r["seed"] == seed]
            if saved:
                if sorted(saved) != sorted(variants):
                    raise ValueError("incomplete saved comparison")
                continue
            order = list(variants)
            random.Random(seed).shuffle(order)
            outputs = {}
            for method in order:
                binary = args.before if method == "before" else exe
                stats, image, digest = draw(binary, path, folder / "frame.pfm", args.spp, seed, args.depth,
                                            variants[method], args.resident, gpu, args.workers)
                if args.reference_spp:
                    stats["relative_l2"] = relative(image, ref)
                outputs[method] = stats, image, digest
            _, original, control = outputs[baseline]
            for rank, (method, (stats, image, digest)) in enumerate(outputs.items()):
                delta = np.abs(image - original)
                rows.append(dict(scene=scene, method=method, seed=seed, rank=rank, same_file=digest == control,
                                 changed=int(np.count_nonzero(delta)), max_abs=float(delta.max()),
                                 delta_l2=relative(image, original) if delta.any() else 0.0, **stats))
            tmp = file.with_suffix(".tmp")
            tmp.write_text(json.dumps(info, default=str, separators=(",", ":")) + "\n")
            tmp.replace(file)
        for method in variants:
            group = [r for r in rows if r["scene"] == scene and r["method"] == method]
            ms = np.median([r["ms"] for r in group])
            mismatches = sum(not r["same_file"] for r in group)
            print(scene, method, round(ms, 4), "ms, different frames", mismatches, flush=True)


if __name__ == "__main__":
    run(options())
