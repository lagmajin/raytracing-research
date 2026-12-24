"""Paired seed analysis of saved emission split experiments (descriptive bootstrap)."""
from itertools import product
import json
from pathlib import Path
import statistics as stats

ROOT = Path("docs/measurements/oidn-color")


def summarize(name, spp):
    raw = json.loads((ROOT / f"{name}.json").read_text(encoding="utf-8"))
    split = json.loads((ROOT / f"{name}-emission.json").read_text(encoding="utf-8"))
    raw = {r["seed"]: r["quality"]["raw"]["corrected_mse"] for r in raw if r["spp"] == spp}
    modes = [{r["seed"]: r for r in split if r["spp"] == spp and r["guided"] == g}
             for g in (False, True)]
    seeds = sorted(raw)
    assert seeds and all(set(m) == set(raw) for m in modes)
    errors = [list(raw[s] for s in seeds)] + [
        [m[s]["quality"]["corrected_mse"] for s in seeds] for m in modes]
    comparisons = []
    for before, after in ((0, 1), (1, 2)):
        delta = [a-b for a, b in zip(errors[before], errors[after])]
        # Enumerate the empirical paired bootstrap exactly for these four seeds.
        boot = sorted(stats.mean(delta[i] for i in sample)
                      for sample in product(range(len(seeds)), repeat=len(seeds)))
        lo, hi = boot[int(.025*(len(boot)-1))], boot[int(.975*(len(boot)-1))]
        comparisons.append(dict(mean_reduction=stats.mean(delta),
                                relative_mean_reduction=stats.mean(delta)/stats.mean(errors[before]),
                                bootstrap_interval=[lo, hi],
                                improved_seeds=sum(d > 0 for d in delta)))
    return dict(scene=name, spp=spp, seeds=seeds,
                mean_corrected_mse=[stats.mean(e) for e in errors],
                raw_to_split=comparisons[0], split_to_guided=comparisons[1],
                resident_ms=[stats.median(stats.median(m[s]["oidn"]["resident_ms"])
                                         for s in seeds) for m in modes])


if __name__ == "__main__":
    rows = [summarize(n, p) for n in ("cornell", "many_lights", "rough") for p in (4, 16, 64)]
    print(json.dumps(rows, indent=2))
