"""Compare a depth-3 inline terminal-emission probe with a four-stage queue path."""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "rt_dxr.exe"
OUT = ROOT / "out" / "wavefront-transport-2bounce"
RESULT = ROOT / "docs" / "measurements" / "wavefront-transport-2bounce.json"
RUNS = 31
SCENES = ("cornell", "many_lights", "specular")
SEEDS = (107, 239, 419)
MASK_MISMATCH_FRACTION_LIMIT = 1e-3
RGB_CHANGED_PIXEL_FRACTION_LIMIT = 1e-3


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for scene_name in SCENES:
        source = (ROOT / "scenes" / f"{scene_name}.rt").read_text()
        scene = OUT / f"{scene_name}-512.rt"
        if "size 64 64" not in source:
            raise RuntimeError(f"Expected 64x64 source scene: {scene_name}")
        scene.write_text(source.replace("size 64 64", "size 512 512", 1))
        for seed in SEEDS:
            order = ["inline", "wavefront", "indirect"]
            random.Random(seed ^ sum(map(ord, scene_name))).shuffle(order)
            modes = {}
            aovs = {}
            for mode in order:
                output = OUT / f"{scene_name}-{seed}-{mode}.pfm"
                command = [str(BUILD), str(scene), str(output), "1", str(seed), "3",
                           "--resident", str(RUNS)]
                command += (["--no-stats", "--probe", "10"] if mode == "inline"
                            else ["--wavefront-transport-2bounce-indirect" if mode == "indirect"
                                  else "--wavefront-transport-2bounce"])
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                metadata = json.loads(Path(str(output) + ".json").read_text())
                times = np.asarray(metadata["resident_ms"], dtype=np.float64)[:, 0]
                aov = np.frombuffer(Path(str(output) + ".aov.raw").read_bytes(),
                                    dtype=np.float32).copy().reshape(-1, 4)
                if len(times) != RUNS or not np.isfinite(times).all() or not np.isfinite(aov).all():
                    raise RuntimeError(f"Invalid measurement: {scene_name}/{seed}/{mode}")
                modes[mode] = {
                    "gpu_dispatch_ms": times.tolist(),
                    "gpu_dispatch_median_ms": float(np.median(times)),
                    "queue_count_depth1": metadata["wavefront_queue_count"],
                    "queue_count_depth2": metadata["wavefront_queue_count_secondary"],
                    "queue_capacity_per_depth": metadata["wavefront_queue_capacity_rays"],
                    "queue_record_bytes": metadata["wavefront_queue_record_bytes"],
                    "queue_bytes": metadata["wavefront_queue_bytes"],
                    "stages": metadata["wavefront_stages"],
                    "adapter": metadata["adapter"],
                }
                aovs[mode] = aov

            ref, candidate = aovs["inline"], aovs["wavefront"]
            rgb_delta = ref[:, :3] - candidate[:, :3]
            ref_hit, candidate_hit = ref[:, 3] < 1e5, candidate[:, 3] < 1e5
            mismatches = int(np.count_nonzero(ref_hit != candidate_hit))
            common_hit = ref_hit & candidate_hit
            distance_delta = ref[common_hit, 3] - candidate[common_hit, 3]
            rgb_max = float(np.max(np.abs(rgb_delta)))
            distance_max = float(np.max(np.abs(distance_delta))) if distance_delta.size else 0.0
            mask_fraction = mismatches / len(ref)
            rgb_changed_pixels = int(np.count_nonzero(np.max(np.abs(rgb_delta), axis=1) > 1e-5))
            rgb_changed_fraction = rgb_changed_pixels / len(ref)
            if (mask_fraction > MASK_MISMATCH_FRACTION_LIMIT
                    or rgb_changed_fraction > RGB_CHANGED_PIXEL_FRACTION_LIMIT):
                raise RuntimeError(
                    f"inline/wavefront mismatch: {scene_name}/{seed}, "
                    f"rgb changed={rgb_changed_pixels}/{len(ref)}, "
                    f"mask={mismatches}/{len(ref)}")
            ratio = (modes["inline"]["gpu_dispatch_median_ms"] /
                     modes["wavefront"]["gpu_dispatch_median_ms"])
            indirect_ratio = (modes["wavefront"]["gpu_dispatch_median_ms"] /
                              modes["indirect"]["gpu_dispatch_median_ms"])
            indirect_delta = aovs["wavefront"] - aovs["indirect"]
            if float(np.max(np.abs(indirect_delta))) != 0.0:
                raise RuntimeError(f"direct/indirect output mismatch: {scene_name}/{seed}")
            rows.append({
                "scene": scene_name, "size": 512, "seed": seed, "runs_per_mode": RUNS,
                "inline_over_wavefront": ratio,
                "direct_over_indirect": indirect_ratio,
                "direct_indirect_max_abs": float(np.max(np.abs(indirect_delta))),
                "comparison": {
                    "rgb_max_abs": rgb_max,
                    "rgb_rms": float(np.sqrt(np.mean(rgb_delta * rgb_delta))),
                    "rgb_mean_abs": float(np.mean(np.abs(rgb_delta))),
                    "rgb_changed_pixels": rgb_changed_pixels,
                    "rgb_changed_pixel_fraction": rgb_changed_fraction,
                    "rgb_sum_delta": [float(v) for v in np.sum(rgb_delta, axis=0)],
                    "terminal_hit_mask_mismatches": mismatches,
                    "terminal_hit_mask_mismatch_fraction": mask_fraction,
                    "common_terminal_distance_max_abs": distance_max,
                    "common_terminal_distance_p99_abs": (
                        float(np.quantile(np.abs(distance_delta), .99)) if distance_delta.size else 0.0),
                    "common_terminal_distance_rms": (
                        float(np.sqrt(np.mean(distance_delta * distance_delta)))
                        if distance_delta.size else 0.0),
                },
                "modes": modes,
            })
            RESULT.write_text(json.dumps({
                "device": modes["inline"]["adapter"],
                "measurement": "GPU timestamp around primary generation/intersection and two compact-queue shade/intersection stages; indirect mode also includes one count-to-dispatch-args compute dispatch and resource transitions. AS build, PSO, readback and file I/O excluded",
                "path": "center camera ray -> first diffuse/mirror scatter -> second diffuse/mirror scatter -> terminal emitter test; no direct lighting, MIS, rough/glass or further bounce",
                "queue_record_bytes": 44,
                "queue_count_buffer": "counters[0] for first secondary queue; counters[1] for second secondary queue",
                "max_queue_bytes": "2 * width * height * 44",
                "runs_per_mode": RUNS,
                "rgb_changed_pixel_fraction_limit": RGB_CHANGED_PIXEL_FRACTION_LIMIT,
                "mask_mismatch_fraction_limit": MASK_MISMATCH_FRACTION_LIMIT,
                "rows": rows,
            }, indent=2) + "\n")
            print(scene_name, seed,
                  f"inline={modes['inline']['gpu_dispatch_median_ms']:.6f}ms",
                  f"wavefront={modes['wavefront']['gpu_dispatch_median_ms']:.6f}ms",
                  f"indirect={modes['indirect']['gpu_dispatch_median_ms']:.6f}ms",
                  f"ratio={ratio:.3f}", f"rgbMax={rgb_max:.3g}",
                  f"mask={mismatches}", f"distanceMax={distance_max:.3g}",
                  f"queues={modes['wavefront']['queue_count_depth1']}/"
                  f"{modes['wavefront']['queue_count_depth2']}", flush=True)


if __name__ == "__main__":
    main()
