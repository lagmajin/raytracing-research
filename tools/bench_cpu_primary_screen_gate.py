"""Compare an opt-in screen/primitive/coverage gate with same-jitter CPU paths."""
import argparse
import json
import pathlib
import subprocess
import tempfile
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[1]
from pfm import read_pfm


def grid_scene(path, width, cells, span=3.0):
    side = span / cells
    lines = [f"size {width} {width}", "camera 0 0 4 0 0 0 0 1 0 45",
             "material m diffuse 0.8 0.6 0.4", "material lamp light 4 4 4"]
    for y in range(cells):
        for x in range(cells):
            px, py = -span / 2 + x * side, -span / 2 + y * side
            lines.append(f"triangle m {px:.12g} {py:.12g} 0 {side:.12g} 0 0 0 {side:.12g} 0")
            lines.append(f"triangle m {px+side:.12g} {py+side:.12g} 0 {-side:.12g} 0 0 0 {-side:.12g} 0")
    # Place a downward-facing emitter just outside the camera frustum so each
    # visible diffuse hit performs the same direct-light/shadow work in all modes.
    lines.append("quad lamp -0.5 2.3 1.5 1 0 0 0 -0.8 0")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")
    return path


def measure_case(exe, root, name, scene, depth, pairs, region=None):
    modes = {"reference": "--camera-shared-jitter",
             "raster": "--camera-shared-jitter-raster",
             "auto": "--camera-shared-jitter-raster-auto"}
    samples = {mode: [] for mode in modes}
    raster_decision = None
    for pair in range(pairs):
        order = list(modes)
        shift = pair % len(order)
        order = order[shift:] + order[:shift]
        pair_images = {}
        for mode in order:
            output = root / f"{name}-{pair}-{mode}.pfm"
            command = [str(exe), str(scene), str(output), "1", "41", str(depth),
                       modes[mode], "--workers", "1"]
            if region:
                command += ["--region", *(str(value) for value in region)]
            start = time.perf_counter()
            result = subprocess.run(command, capture_output=True, text=True)
            wall_ms = (time.perf_counter() - start) * 1000
            if result.returncode:
                raise RuntimeError(f"{command}: {result.stdout}\n{result.stderr}")
            metadata = json.loads(pathlib.Path(str(output) + ".json").read_text(encoding="utf-8"))
            if mode != "auto" and (metadata["cpu_primary_auto_gate"] or
                                    metadata["cpu_primary_gate_probes"] != 0):
                raise AssertionError("the opt-in gate must stay disabled in reference and raster modes")
            pair_images[mode] = read_pfm(output)
            samples[mode].append({"render_ms": metadata["render_ms"], "process_ms": wall_ms,
                                  "setup_ms": metadata["cpu_primary_raster_setup_ms"],
                                  "raster_used": metadata["cpu_primary_raster_used"],
                                  "gate_probes": metadata["cpu_primary_gate_probes"],
                                  "gate_hits": metadata["cpu_primary_gate_hits"],
                                  "gate_candidates": metadata["cpu_primary_gate_projected_candidates"],
                                  "gate_primitive_limit": metadata["cpu_primary_gate_primitive_limit"],
                                  "scene_primitives": metadata["cpu_primary_gate_scene_primitives"],
                                  "fallback_reason": metadata["cpu_primary_fallback_reason"],
                                  "auto_gate": metadata["cpu_primary_auto_gate"]})
            if mode == "auto":
                raster_decision = {key: samples[mode][-1][key] for key in
                                   ("raster_used", "gate_probes", "gate_hits", "gate_candidates",
                                    "gate_primitive_limit", "scene_primitives", "fallback_reason")}
        for mode in ("raster", "auto"):
            np.testing.assert_array_equal(pair_images["reference"], pair_images[mode],
                                          err_msg=f"{name}: {mode} PFM differs from same-jitter reference")

    ratios = [samples["auto"][i]["render_ms"] / samples["reference"][i]["render_ms"]
              for i in range(pairs)]
    return {"name": name, "width": json.loads(
                pathlib.Path(str(root / f"{name}-0-reference.pfm") + ".json").read_text())["width"],
            "region": list(region) if region else None, "pairs": pairs, "seed": 41,
            "raster_gate_decision": raster_decision,
            "pfm_exact_for_reference_raster_and_auto": True,
            "median_render_ms": {mode: float(np.median([sample["render_ms"] for sample in values]))
                                 for mode, values in samples.items()},
            "median_process_ms": {mode: float(np.median([sample["process_ms"] for sample in values]))
                                  for mode, values in samples.items()},
            "auto_over_reference_render_ratio_median": float(np.median(ratios)),
            "auto_faster_pairs": sum(ratio < 1 for ratio in ratios),
            "auto_render_ratio_samples": ratios,
            "raw_samples": samples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rt_render", type=pathlib.Path)
    parser.add_argument("--pairs", type=int, default=9)
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()
    if args.pairs < 3:
        parser.error("pairs must be at least 3")
    exe = args.rt_render.resolve()
    if not exe.is_file():
        parser.error(f"renderer does not exist: {exe}")
    with tempfile.TemporaryDirectory(prefix="cpu-primary-screen-gate-") as temp:
        root = pathlib.Path(temp)
        cases = [
            ("triangles", ROOT / "scenes" / "triangles.rt", 4, None),
            ("cornell", ROOT / "scenes" / "cornell.rt", 4, None),
            ("full16_t512", grid_scene(root / "full16.rt", 16, 16), 1, None),
            ("full32_t512", grid_scene(root / "full32.rt", 32, 16), 1, None),
            ("full64_t512", grid_scene(root / "full64.rt", 64, 16), 1, None),
            ("quarter64_t512", grid_scene(root / "quarter64.rt", 64, 16, .75), 1, None),
            ("quarter64_t128", grid_scene(root / "quarter64-small.rt", 64, 8, 1.5), 1, None),
            ("roi64_t128", grid_scene(root / "roi64.rt", 64, 8), 1, (28, 28, 8, 8)),
        ]
        results = [measure_case(exe, root, name, scene, depth, args.pairs, region)
                   for name, scene, depth, region in cases]
        report = {"version": 1, "renderer": str(exe), "renderer_sha256": __import__("hashlib").sha256(
                  exe.read_bytes()).hexdigest(), "spp": 1, "camera_sampler": "seeded frame-wide jitter",
                  "workers": 1, "pairs": args.pairs, "order": "rotating reference/raster/auto",
                  "results": results}
        serialized = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(serialized, encoding="utf-8")
        else:
            print(serialized)


if __name__ == "__main__":
    raise SystemExit(main())
