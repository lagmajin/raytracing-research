"""Measure light-geometry caching as identical emitter area is subdivided."""
from pathlib import Path
import json
import random
import statistics
import subprocess
import numpy as np

from reference import read_pfm

SEEDS = (61, 79, 107, 121, 149, 181, 191, 193)
DIVISIONS = (1, 2, 4)  # 36, 144, and 576 emissive quads
REPEATS = 7
PAIRS_PER_SEED = 3
METHODS = {"base": [], "cached": ["--cache-light-geometry"]}


def subdivide_emitters(source: str, divisions: int) -> str:
    output = []
    emitters = 0
    for line in source.splitlines():
        fields = line.split()
        if len(fields) == 11 and fields[0] == "quad" and fields[1].startswith("lamp"):
            values = np.array([float(value) for value in fields[2:]], dtype=np.float64)
            p, u, v = values[:3], values[3:6], values[6:9]
            if np.any(values[9:] != 0):
                raise ValueError(f"unexpected emitter quad fields: {line}")
            for j in range(divisions):
                for i in range(divisions):
                    q = np.concatenate((p + u * (i / divisions) + v * (j / divisions),
                                        u / divisions, v / divisions))
                    output.append("quad " + fields[1] + " " + " ".join(f"{x:.17g}" for x in q))
            emitters += 1
        else:
            output.append(line)
    if emitters != 36:
        raise ValueError(f"expected 36 source lights, found {emitters}")
    return "\n".join(output) + "\n"


def main() -> None:
    executable = Path("build/rt_render.exe")
    if not executable.exists():
        raise FileNotFoundError("build/rt_render.exe is required")
    source = Path("scenes/many_lights.rt").read_text(encoding="utf-8")
    root = Path("out/light-geometry-scale")
    root.mkdir(exist_ok=True, parents=True)
    rows = []
    for divisions in DIVISIONS:
        name = f"lights_{36 * divisions * divisions}"
        scene = root / f"{name}.rt"
        scene.write_text(subdivide_emitters(source, divisions), encoding="utf-8", newline="\n")
        for seed in SEEDS:
            for pair in range(PAIRS_PER_SEED):
                order = list(METHODS)
                random.Random(seed * 19 + divisions * 31 + pair).shuffle(order)
                baseline = None
                baseline_counts = None
                for method in order:
                    output = root / f"{name}-{seed}-{pair}-{method}.pfm"
                    args = [str(executable), str(scene), str(output), "4", str(seed), "5",
                            "--camera-strata", "--sah", "--avx2", "--compact8", "--near-auto",
                            "--resident", str(REPEATS), *METHODS[method]]
                    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
                    image = read_pfm(output)
                    meta = json.loads(Path(str(output) + ".json").read_text(encoding="utf-8"))
                    counts = {key: meta[key] for key in ("primary_rays", "bounce_rays", "shadow_rays",
                                                           "box_tests", "primitive_tests")}
                    if baseline is None:
                        baseline, baseline_counts = image.copy(), counts
                    exact = bool(np.array_equal(image, baseline))
                    same_counts = counts == baseline_counts
                    if not exact or not same_counts:
                        raise AssertionError((name, seed, pair, method, exact, same_counts,
                                              float(np.max(np.abs(image - baseline)))))
                    rows.append({"scene": name, "lights": 36 * divisions * divisions, "seed": seed,
                                 "pair": pair, "method": method,
                                 "render_ms": float(np.median(meta["resident_ms"])),
                                 "resident_ms": meta["resident_ms"], "build_ms": meta["build_ms"],
                                 "light_geometry_bytes": meta["light_geometry_bytes"],
                                 "light_weight_evaluations": meta["light_weight_evaluations"],
                                 "exact_match": exact, "counters_match": same_counts})
                    print(name, "seed", seed, "pair", pair + 1, "method", method, flush=True)

    summaries = []
    for divisions in DIVISIONS:
        name = f"lights_{36 * divisions * divisions}"
        grouped = {}
        for seed in SEEDS:
            base = {row["pair"]: row for row in rows if row["scene"] == name and
                    row["seed"] == seed and row["method"] == "base"}
            cached = {row["pair"]: row for row in rows if row["scene"] == name and
                      row["seed"] == seed and row["method"] == "cached"}
            grouped[seed] = [base[pair]["render_ms"] / cached[pair]["render_ms"]
                             for pair in range(PAIRS_PER_SEED)]
        ratios = [ratio for seed in SEEDS for ratio in grouped[seed]]
        rng = random.Random(sum(map(ord, name)) + 3791)
        boot = []
        for _ in range(50000):
            sample = []
            for seed in rng.choices(SEEDS, k=len(SEEDS)):
                sample.extend(rng.choices(grouped[seed], k=PAIRS_PER_SEED))
            boot.append(statistics.median(sample))
        boot.sort()
        base_rows = [row for row in rows if row["scene"] == name and row["method"] == "base"]
        cached_rows = [row for row in rows if row["scene"] == name and row["method"] == "cached"]
        summaries.append({"scene": name, "lights": 36 * divisions * divisions,
                          "pairs_per_seed": PAIRS_PER_SEED,
                          "base_ms_median": statistics.median(row["render_ms"] for row in base_rows),
                          "cached_ms_median": statistics.median(row["render_ms"] for row in cached_rows),
                          "ratio_base_over_cached_median": statistics.median(ratios),
                          "ratio_hierarchical_bootstrap_median_95": [
                              boot[int((len(boot) - 1) * .025)], boot[int((len(boot) - 1) * .975)]],
                          "ratio_by_seed_median": {str(seed): statistics.median(grouped[seed]) for seed in SEEDS},
                          "ratio_pairs_over_one": sum(ratio > 1 for ratio in ratios),
                          "ratio_pair_count": len(ratios),
                          "light_geometry_bytes": int(statistics.median(
                              row["light_geometry_bytes"] for row in cached_rows))})
        print(name, summaries[-1], flush=True)
    Path("docs/measurements/limits/light-geometry-scale.json").write_text(
        json.dumps({"divisions": list(DIVISIONS), "seeds": list(SEEDS),
                    "pairs_per_seed": PAIRS_PER_SEED, "resident_repeats": REPEATS,
                    "summary": summaries, "rows": rows}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
