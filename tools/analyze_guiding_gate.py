"""Evaluate a pilot gate on saved OpenPGL variance and timing measurements."""
from itertools import combinations
import json
from pathlib import Path
import statistics as s


def evaluate(point, pilot_count):
    trials = point["trials"]
    runs = {}
    for trial in trials:
        for r in trial["runs"]:
            runs.setdefault((r["seed"], r["mixed"]), []).append(r)
    seeds = sorted({k[0] for k in runs})
    # Timing repeats use identical random samples; count variance once.
    def cost(ids, mode):
        variance = s.mean(runs[i, mode][0]["variance"] for i in ids)
        ms = s.mean(s.median(r["ms"] for r in runs[i, mode]) for i in ids)
        return variance*ms

    choices, ratios, pilot_ms = [], [], []
    for pilot in combinations(seeds, pilot_count):
        holdout = sorted(set(seeds)-set(pilot))
        chosen = int(cost(pilot, 1) < cost(pilot, 0))
        choices.append(chosen)
        ratios.append(cost(holdout, chosen)/cost(holdout, 0))
        pilot_ms.append(sum(s.median(r["ms"] for r in runs[i, mode])
                            for i in pilot for mode in (0, 1)))
    return dict(pilot_seeds=pilot_count, folds=len(choices),
                choose_guided_fraction=s.mean(choices),
                worse_than_cosine_fraction=s.mean(r > 1 for r in ratios),
                mean_heldout_variance_time_ratio=s.mean(ratios),
                mean_pilot_sampling_ms=s.mean(pilot_ms),
                training_ms=s.median(t["collect_ms"]+t["build_ms"] for t in trials))


if __name__ == "__main__":
    data = json.loads(Path("docs/measurements/openpgl-cornell-points.json").read_text(encoding="utf-8"))
    rows = [dict(point=p["point"], training_seed=t["summary"]["training_seed"],
                 **evaluate(t, n)) for p in data["points"] for t in p["training"] for n in (1, 2, 4)]
    print(json.dumps(rows, indent=2))
