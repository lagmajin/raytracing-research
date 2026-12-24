"""Compare atomic and wave-aggregated append for one-bounce DXR queues."""
from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build" / "rt_dxr.exe"
OUT = ROOT / "out" / "wavefront-transport"
RESULT = ROOT / "docs" / "measurements" / "wavefront-transport.json"
RUNS = 31
SCENES = ("cornell", "many_lights", "specular")
SEEDS = (107, 239, 419)
MODES = ("inline", "atomic", "grouped")
RGB_MAX_ABS_LIMIT = 1e-5
MASK_MISMATCH_FRACTION_LIMIT = 1e-3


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
            order = list(MODES)
            random.Random(seed ^ sum(map(ord, scene_name))).shuffle(order)
            measurements = {}
            aovs = {}
            for mode in order:
                output = OUT / f"{scene_name}-{seed}-{mode}.pfm"
                command = [str(BUILD), str(scene), str(output), "1", str(seed), "2",
                           "--resident", str(RUNS)]
                if mode == "inline":
                    command += ["--no-stats", "--probe", "9"]
                elif mode == "atomic":
                    command += ["--wavefront-transport"]
                else:
                    command += ["--wavefront-transport-grouped"]
                subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
                metadata = json.loads(Path(str(output) + ".json").read_text())
                times = np.asarray(metadata["resident_ms"], dtype=np.float64)[:, 0]
                aov = np.frombuffer(Path(str(output) + ".aov.raw").read_bytes(),
                                    dtype=np.float32).copy().reshape(-1, 4)
                if len(times) != RUNS or not np.isfinite(times).all() or not np.isfinite(aov).all():
                    raise RuntimeError(f"Invalid measurement: {scene_name}/{seed}/{mode}")
                measurements[mode] = {
                    "gpu_dispatch_ms": times.tolist(),
                    "gpu_dispatch_median_ms": float(np.median(times)),
                    "queue_count": metadata["wavefront_queue_count"],
                    "queue_capacity": metadata["wavefront_queue_capacity_rays"],
                    "queue_record_bytes": metadata["wavefront_queue_record_bytes"],
                    "queue_bytes": metadata["wavefront_queue_bytes"],
                    "stages": metadata["wavefront_stages"],
                    "adapter": metadata["adapter"],
                }
                aovs[mode] = aov

            comparisons = {}
            for mode in ("atomic", "grouped"):
                ref, candidate = aovs["inline"], aovs[mode]
                rgb_delta = ref[:, :3] - candidate[:, :3]
                ref_hit, candidate_hit = ref[:, 3] < 1e5, candidate[:, 3] < 1e5
                mismatches = int(np.count_nonzero(ref_hit != candidate_hit))
                common_hit = ref_hit & candidate_hit
                distance_delta = ref[common_hit, 3] - candidate[common_hit, 3]
                rgb_max = float(np.max(np.abs(rgb_delta)))
                mismatch_fraction = mismatches / len(ref)
                if rgb_max > RGB_MAX_ABS_LIMIT or mismatch_fraction > MASK_MISMATCH_FRACTION_LIMIT:
                    raise RuntimeError(
                        f"inline/{mode} mismatch: {scene_name}/{seed}, "
                        f"rgb={rgb_max}, mask={mismatches}/{len(ref)}")
                comparisons[mode] = {
                    "rgb_max_abs": rgb_max,
                    "rgb_rms": float(np.sqrt(np.mean(rgb_delta * rgb_delta))),
                    "secondary_hit_mask_mismatches": mismatches,
                    "secondary_hit_mask_mismatch_fraction": mismatch_fraction,
                    "common_secondary_distance_max_abs": (
                        float(np.max(np.abs(distance_delta))) if distance_delta.size else 0.0),
                    "common_secondary_distance_rms": (
                        float(np.sqrt(np.mean(distance_delta * distance_delta)))
                        if distance_delta.size else 0.0),
                }
            ratios = {mode: measurements["inline"]["gpu_dispatch_median_ms"] /
                      measurements[mode]["gpu_dispatch_median_ms"]
                      for mode in ("atomic", "grouped")}
            rows.append({"scene": scene_name, "size": 512, "seed": seed,
                         "runs_per_mode": RUNS, "inline_over_wavefront": ratios,
                         "comparisons": comparisons, "modes": measurements})
            RESULT.write_text(json.dumps({
                "device": measurements["inline"]["adapter"],
                "measurement": "GPU timestamp around primary generation/intersection, queue append, and secondary intersection/scatter; AS build, PSO, readback and file I/O excluded",
                "path": "center camera ray -> diffuse/mirror surface event -> one secondary ray -> front-facing terminal emitter contribution; no direct lighting, MIS or further bounces",
                "queue_record_bytes": 44,
                "queue_fields": ["pixel_id", "origin_xyz", "direction_xyz", "throughput_xyz", "rng_state"],
                "append_variants": {
                    "atomic": "one InterlockedAdd per surviving ray",
                    "grouped": "WaveActiveCountBits + WavePrefixCountBits, one InterlockedAdd per active wave",
                },
                "runs_per_mode": RUNS,
                "rgb_max_abs_limit": RGB_MAX_ABS_LIMIT,
                "mask_mismatch_fraction_limit": MASK_MISMATCH_FRACTION_LIMIT,
                "rows": rows,
            }, indent=2) + "\n")
            print(scene_name, seed,
                  *(f"{mode}={measurements[mode]['gpu_dispatch_median_ms']:.6f}ms"
                    for mode in MODES),
                  f"ratios=inline/atomic:{ratios['atomic']:.3f},grouped:{ratios['grouped']:.3f}",
                  f"rgbMax={comparisons['grouped']['rgb_max_abs']:.3g}",
                  f"mask={comparisons['grouped']['secondary_hit_mask_mismatches']}",
                  flush=True)


if __name__ == "__main__":
    main()
