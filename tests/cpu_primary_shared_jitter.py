"""Verify a seed-derived frame-wide camera jitter shared with CPU raster primary."""
import argparse
import json
import math
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from pfm import read_pfm


def invoke(exe, scene, output, seed, option, guide=True):
    command = [str(exe), str(scene), str(output), "1", str(seed), "4"]
    if option:
        command.append(option)
    if guide:
        command.extend(("--denoise-aov", str(output) + "-guide"))
    start = time.perf_counter()
    result = subprocess.run(command, capture_output=True, text=True)
    elapsed = (time.perf_counter() - start) * 1000
    if result.returncode:
        raise AssertionError(f"{command}: {result.stdout}\n{result.stderr}")
    metadata = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
    images = {"beauty": read_pfm(output)}
    if guide:
        prefix = str(output) + "-guide"
        images["albedo"] = read_pfm(prefix + ".albedo.pfm")
        images["normal"] = read_pfm(prefix + ".normal.pfm")
    return metadata, images, elapsed


def compare_pair(exe, root, scene, name, seed, depth=4):
    ref = root / f"{name}-ref.pfm"
    ras = root / f"{name}-ras.pfm"
    # Set the scene depth from the helper argument, keeping all other CLI args identical.
    results = []
    for output, option in ((ref, "--camera-shared-jitter"),
                           (ras, "--camera-shared-jitter-raster")):
        command = [str(exe), str(scene), str(output), "1", str(seed), str(depth), option,
                   "--denoise-aov", str(output) + "-guide"]
        p = subprocess.run(command, capture_output=True, text=True)
        if p.returncode:
            raise AssertionError(f"{command}: {p.stdout}\n{p.stderr}")
        meta = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
        images = {"beauty": read_pfm(output)}
        prefix = str(output) + "-guide"
        images["albedo"] = read_pfm(prefix + ".albedo.pfm")
        images["normal"] = read_pfm(prefix + ".normal.pfm")
        results.append((meta, images))
    (rm, ri), (gm, gi) = results
    assert rm["camera_sampler"] == gm["camera_sampler"] == "shared-jitter"
    assert rm["camera_jitter"] == gm["camera_jitter"]
    assert 0 <= rm["camera_jitter"][0] < 1 and 0 <= rm["camera_jitter"][1] < 1
    assert rm["camera_center"] is False and gm["camera_center"] is False
    assert gm["cpu_primary_raster_used"] is True
    for channel in ri:
        np.testing.assert_array_equal(ri[channel], gi[channel], err_msg=f"{name} {channel}")
    return rm, gm, ri


def benchmark(exe, pairs):
    for scene_name in ("triangles.rt", "cornell.rt"):
        scene = ROOT / "scenes" / scene_name
        ratios, process_ratios, wins = [], [], 0
        with tempfile.TemporaryDirectory(prefix="shared-jitter-bench-") as temp:
            root = Path(temp)
            for pair in range(pairs):
                modes = (("reference", "--camera-shared-jitter"),
                         ("raster", "--camera-shared-jitter-raster"))
                if pair & 1:
                    modes = tuple(reversed(modes))
                values = {}
                for name, option in modes:
                    output = root / f"{pair}-{name}.pfm"
                    meta, _, wall = invoke(exe, scene, output, 41, option, guide=False)
                    values[name] = (meta["render_ms"], wall)
                ratios.append(values["raster"][0] / values["reference"][0])
                process_ratios.append(values["raster"][1] / values["reference"][1])
                wins += values["raster"][0] < values["reference"][0]
        print(f"{scene_name}: median render ratio={statistics.median(ratios):.3f}, "
              f"raster wins={wins}/{pairs}, median process ratio={statistics.median(process_ratios):.3f}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_render", type=Path)
    parser.add_argument("--bench-pairs", type=int, default=0)
    args = parser.parse_args()
    exe = args.rt_render.resolve()
    assert args.bench_pairs >= 0
    with tempfile.TemporaryDirectory(prefix="cpu-primary-shared-jitter-") as temp:
        root = Path(temp)
        for scene_name in ("triangles.rt", "cornell.rt"):
            ref, ras, _ = compare_pair(exe, root, ROOT / "scenes" / scene_name,
                                       scene_name.removesuffix(".rt"), 41)
            print(f"{scene_name}: offset={ref['camera_jitter']} candidate_tests="
                  f"{ras['cpu_primary_primitive_tests']} bvh_fallbacks={ras['cpu_primary_bvh_fallbacks']}; exact PFM")

        edge = root / "horizontal-edge.rt"
        edge.write_text("""size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material surface diffuse 1 1 1
quad surface -2 -0.0517767 0 4 0 0 0 -3 0
""", encoding="ascii")
        offsets, row_samples = set(), []
        for seed in range(1, 17):
            ref, _, images = compare_pair(exe, root, edge, f"edge-{seed}", seed, depth=1)
            offsets.add(tuple(ref["camera_jitter"]))
            row = images["albedo"][16, 4:28, 0]
            assert np.ptp(row) == 0, (seed, row)
            row_samples.append(float(row.mean()))
        coverage = sum(row_samples) / len(row_samples)
        assert len(offsets) >= 15, len(offsets)
        assert .25 <= coverage <= .75, coverage
        assert all(value in (0, 1) for value in row_samples)
        print(f"horizontal edge: {len(offsets)} distinct offsets, progressive row coverage={coverage:.3f}; "
              "all pixels in the edge row share each frame's same coverage sample")

        # Put a second silhouette exactly through one shared sample to exercise
        # the existing projected-edge fallback at a non-center location.
        jitter_y = compare_pair(exe, root, ROOT / "scenes" / "triangles.rt", "edge-seed-source", 41)[0]["camera_jitter"][1]
        edge_y = -jitter_y * math.tan(math.radians(22.5)) / 4
        exact_edge = root / "exact-sample-edge.rt"
        exact_edge.write_text(f"""size 32 32
camera 0 0 4 0 0 0 0 1 0 45
material surface diffuse 1 1 1
quad surface -2 {edge_y:.17g} 0 4 0 0 0 -3 0
""", encoding="ascii")
        _, exact_meta, _ = compare_pair(exe, root, exact_edge, "exact-sample-edge", 41, depth=1)
        assert exact_meta["cpu_primary_bvh_fallbacks"] >= 24, exact_meta["cpu_primary_bvh_fallbacks"]
        print(f"exact projected edge: bvh_fallbacks={exact_meta['cpu_primary_bvh_fallbacks']}")

        # Existing center and default samplers remain distinct from shared jitter.
        scene = ROOT / "scenes" / "triangles.rt"
        center_meta, _, _ = invoke(exe, scene, root / "center.pfm", 41, "--camera-center")
        default_meta, _, _ = invoke(exe, scene, root / "default.pfm", 41, None)
        assert center_meta["camera_sampler"] == "center" and center_meta["camera_jitter"] is None
        assert default_meta["camera_sampler"] == "legacy" and default_meta["camera_jitter"] is None

    if args.bench_pairs:
        benchmark(exe, args.bench_pairs)
    print("CPU shared-jitter parity passed.")


if __name__ == "__main__":
    main()
