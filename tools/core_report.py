"""Summarize complete bench_core.py runs without storing images or local paths."""
import argparse
import json
from math import ceil, isfinite
from pathlib import Path
from statistics import median

import numpy as np


def rounded(x):
    return round(x, 9) if isinstance(x, float) else x


def compare(group, control):
    current = median(r["ms"] for r in group)
    baseline = median(r["ms"] for r in control)
    savings = baseline - current
    pairs = [100 * (a["ms"] - b["ms"]) / a["ms"] for a, b in zip(control, group)]
    result = dict(wins=sum(x > 0 for x in pairs), reduction_pct=round(100 * savings / baseline, 4),
                  paired_median_pct=round(median(pairs), 4))
    if group[0].get("custom_build_ms") is not None:
        delta = (median(r["custom_build_ms"] for r in group) -
                 median(r["custom_build_ms"] for r in control))
        # How many draws until the extra CPU construction cost is covered?
        result["amortize_frames"] = max(1, ceil(delta / savings)) if savings > 0 else None
    return result


def summarize(run):
    config = run["config"]
    methods = run["variants"]
    seeds = config["seeds"]
    scenes = config["scenes"]
    baseline = next(iter(methods))
    rows = {(r["scene"], r["method"], r["seed"]): r for r in run["rows"]}
    expected = {(s, m, i) for s in scenes for m in methods for i in seeds}
    if len(rows) != len(run["rows"]) or rows.keys() != expected:
        raise ValueError("need exactly one record for each scene, method and seed")
    for r in rows.values():
        if (len(r["resident_ms"]) != config["resident"] or
                not all(isfinite(x) and x > 0 for x in r["resident_ms"]) or
                median(r["resident_ms"]) != r["ms"]):
            raise ValueError("invalid resident measurements")
    meta = {k: config[k] for k in ("suite", "cpu", "width", "depth", "spp", "reference_spp",
                                  "workers", "resident", "seeds")}
    meta.update({k: run[k] for k in ("host", "renderer", "before_renderer", "scene_hashes") if run.get(k)})
    if "adapter" in run["rows"][0]:
        meta["adapter"] = run["rows"][0]["adapter"]
        del meta["workers"]
    mismatches = [{k: r[k] for k in ("scene", "method", "seed", "changed", "max_abs", "delta_l2") if k in r}
                  for r in run["rows"] if not r["same_file"]]
    result = dict(config=meta, methods=methods, frames=len(rows), mismatches=mismatches,
                  references=run["references"], scenes={})
    skip = {"scene", "seed", "rank", "method", "resident_ms", "same_file", "changed", "max_abs",
            "delta_l2", "adapter", "gpu_dispatch_ms"}
    for scene in scenes:
        groups = {name: [rows[scene, name, seed] for seed in seeds] for name in methods}
        summary = result["scenes"][scene] = {}
        for name, group in groups.items():
            times = [r["ms"] for r in group]
            metrics = {k: rounded(median(r[k] for r in group)) for k, val in group[0].items()
                       if k not in skip and type(val) in (int, float)}
            metrics.update(seed_ms=times, p95_ms=rounded(float(np.percentile(times, 95))))
            if "custom_build_ms" in metrics:
                metrics["seed_build_ms"] = [r["custom_build_ms"] for r in group]
            for control in (baseline, "before"):
                if control in methods and control != name:
                    metrics["vs_" + control] = compare(group, groups[control])
            summary[name] = metrics
    return result


def write_report(file, report):
    # Keep one line per method so that diffs identify which combination changed.
    def encode(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    lines = ["{"] + [f'  "{k}": {encode(v)},' for k, v in report.items() if k != "scenes"]
    lines.append('  "scenes": {')
    blocks = []
    for scene, group in report["scenes"].items():
        methods = [f'      {encode(name)}: {encode(metrics)}' for name, metrics in group.items()]
        blocks.append(f'    {encode(scene)}: {{\n' + ',\n'.join(methods) + '\n    }')
    lines.extend([",\n".join(blocks), "  }", "}"])
    file.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("labels", nargs="+")
    ap.add_argument("--root", type=Path, default=Path("out/core"))
    ap.add_argument("--output", type=Path, default=Path("out/core/reports"))
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for label in args.labels:
        report = summarize(json.loads((args.root / label / "results.json").read_text()))
        write_report(args.output / (label + ".json"), report)
        print(label, "frames", report["frames"], "different", len(report["mismatches"]))
