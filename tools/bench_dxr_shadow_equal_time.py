"""Pilot and holdout equal-time test for unbiased DXR shadow roulette."""
import json
import random
import statistics
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm


ROOT = Path(__file__).resolve().parents[1]
PILOT_SEEDS = (601, 603, 607, 613, 617)
HOLDOUT_SEEDS = (701, 709, 719, 727, 733, 739, 743, 751, 757, 761, 769, 773)
ROULETTE_SPP = (32, 40, 48, 56, 64, 72, 80)
BASE_SPP = 64
TAU = 0.1
DEPTH = 8
RESIDENT = 11


def run(executable, scene, out, seed, spp, roulette, refs):
    args = [str(executable), str(scene), str(out), str(spp), str(seed), str(DEPTH),
            *( ["--shadow-roulette", str(TAU)] if roulette else [] ),
            "--resident", str(RESIDENT)]
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
    meta = json.loads(Path(str(out) + ".json").read_text(encoding="utf-8"))
    image = read_pfm(out).astype(np.float64)
    expected_tau = TAU if roulette else 0
    if not meta["stats_enabled"] or abs(meta["shadow_roulette"] - expected_tau) > 1e-6:
        raise RuntimeError(f"renderer mode mismatch: {meta}")
    cross_mse = float(np.mean([np.mean((image - refs[i]) * (image - refs[j]))
                               for i in range(len(refs)) for j in range(i + 1, len(refs))]))
    ref_noise_floor = float(np.mean(np.var(np.stack(refs), axis=0, ddof=1)) / len(refs))
    return {"seed": seed, "spp": spp, "mode": "roulette" if roulette else "zero",
            "gpu_ms": [sample[0] for sample in meta["resident_ms"]],
            "submit_wall_ms": [sample[1] for sample in meta["resident_ms"]],
            "process_ms": meta["gpu_dispatch_ms"], "cross_reference_mse": cross_mse,
            "shadow_rays": meta["shadow_rays"], "bounce_rays": meta["bounce_rays"],
            "reference_noise_floor": ref_noise_floor}


def main():
    executable = ROOT / "build" / "rt_dxr.exe"
    scene = ROOT / "scenes" / "cornell.rt"
    out_dir = ROOT / "out" / "dxr-shadow-equal-time"
    out_dir.mkdir(parents=True, exist_ok=True)
    refs_dir = ROOT / "out" / "direct_budget_refs"
    refs = tuple(read_pfm(path).astype(np.float64) for path in (
        refs_dir / "cornell_ref.pfm", refs_dir / "cornell_ref2.pfm",
        out_dir / "cornell_ref3.pfm", out_dir / "cornell_ref4.pfm",
        out_dir / "cornell_ref5.pfm", out_dir / "cornell_ref6.pfm",
        out_dir / "cornell_ref7.pfm", out_dir / "cornell_ref8.pfm"))
    out = out_dir / "render.pfm"
    rng = random.Random(51731)
    pilot = []
    for seed in PILOT_SEEDS:
        modes = [("zero", BASE_SPP)] + [("roulette", spp) for spp in ROULETTE_SPP]
        rng.shuffle(modes)
        for mode, spp in modes:
            pilot.append(run(executable, scene, out, seed, spp, mode == "roulette", refs))
        print("pilot seed", seed, "complete", flush=True)

    pilot_base = [statistics.median(row["gpu_ms"]) for row in pilot
                  if row["mode"] == "zero"]
    target_ms = statistics.median(pilot_base)
    candidates = []
    for spp in ROULETTE_SPP:
        times = [statistics.median(row["gpu_ms"]) for row in pilot
                 if row["mode"] == "roulette" and row["spp"] == spp]
        candidates.append((abs(statistics.median(times) - target_ms), spp,
                           statistics.median(times)))
    _, chosen_spp, chosen_ms = min(candidates)
    print("pilot target", target_ms, "roulette spp", chosen_spp, "time", chosen_ms, flush=True)

    holdout = []
    for seed in HOLDOUT_SEEDS:
        modes = [("zero", BASE_SPP), ("roulette", chosen_spp)]
        rng.shuffle(modes)
        pair = {}
        for mode, spp in modes:
            row = run(executable, scene, out, seed, spp, mode == "roulette", refs)
            holdout.append(row)
            pair[mode] = row
        if pair["zero"]["bounce_rays"] != pair["roulette"]["bounce_rays"]:
            raise AssertionError(f"bounce count changed for seed {seed}")
        print("holdout seed", seed, "complete", flush=True)

    paired = []
    for seed in HOLDOUT_SEEDS:
        zero = next(row for row in holdout if row["seed"] == seed and row["mode"] == "zero")
        roulette = next(row for row in holdout if row["seed"] == seed and row["mode"] == "roulette")
        paired.append({"seed": seed,
                       "time_ratio": statistics.median(roulette["gpu_ms"]) /
                                     statistics.median(zero["gpu_ms"]),
                       "mse_delta": roulette["cross_reference_mse"] - zero["cross_reference_mse"],
                       "zero_mse": zero["cross_reference_mse"],
                       "roulette_mse": roulette["cross_reference_mse"],
                       "zero_shadow_rays": zero["shadow_rays"],
                       "roulette_shadow_rays": roulette["shadow_rays"]})
    boot_rng = random.Random(88429)
    ratio_boot, delta_boot = [], []
    for _ in range(50000):
        sample = boot_rng.choices(paired, k=len(paired))
        ratio_boot.append(statistics.median(row["time_ratio"] for row in sample))
        delta_boot.append(statistics.mean(row["mse_delta"] for row in sample))
    ratio_boot.sort()
    delta_boot.sort()
    summary = {"base_spp": BASE_SPP, "roulette_spp": chosen_spp, "tau": TAU,
               "pilot_target_gpu_ms": target_ms, "pilot_roulette_gpu_ms": chosen_ms,
               "zero_gpu_ms_median": statistics.median(
                   statistics.median(row["gpu_ms"]) for row in holdout if row["mode"] == "zero"),
               "roulette_gpu_ms_median": statistics.median(
                   statistics.median(row["gpu_ms"]) for row in holdout if row["mode"] == "roulette"),
               "time_ratio_median": statistics.median(row["time_ratio"] for row in paired),
               "time_ratio_bootstrap_median_95": [ratio_boot[1249], ratio_boot[48749]],
               "zero_corrected_mse_mean": statistics.mean(row["zero_mse"] for row in paired),
               "roulette_corrected_mse_mean": statistics.mean(row["roulette_mse"] for row in paired),
               "mse_delta_mean": statistics.mean(row["mse_delta"] for row in paired),
               "mse_delta_bootstrap_mean_95": [delta_boot[1249], delta_boot[48749]],
               "shadow_ray_reduction_fraction_median": statistics.median(
                   1 - row["roulette_shadow_rays"] / row["zero_shadow_rays"] for row in paired),
               "paired": paired}
    report = {"environment": {"gpu": "RTX 4070 Ti", "driver": "621.47",
                               "api": "DXR 1.1 inline", "depth": DEPTH,
                               "spp_pilot_base": BASE_SPP, "tau": TAU,
                               "resident_dispatches": RESIDENT,
                               "pilot_seeds": list(PILOT_SEEDS),
                               "pilot_roulette_spp_candidates": list(ROULETTE_SPP),
                               "pilot_selection": "candidate whose median resident GPU time is closest to median 64-spp zero-mode pilot time",
                               "holdout_seeds": list(HOLDOUT_SEEDS),
                               "reference": "eight independent Mitsuba 4096 spp images (seed 19, 9019, 19019, 29019, 39019, 49019, 59019, 69019)",
                               "mse": "mean of all pairwise mean((render-refA)*(render-refB)) cross-estimates",
                               "reference_noise_floor": "mean pixel variance across eight refs divided by eight"},
             "summary": summary, "pilot": pilot, "holdout": holdout}
    path = ROOT / "docs" / "measurements" / "dxr-shadow-equal-time-cornell.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
