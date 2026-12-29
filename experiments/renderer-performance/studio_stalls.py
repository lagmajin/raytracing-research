"""Summarize whole DXR stall bursts in studio_ab logs with RT_STUDIO_TIMING=1."""
import argparse
import json
from pathlib import Path
from statistics import median


def summarize(log, threshold):
    samples = []
    wait = {}
    budgets = []
    for line in log:
        if line.startswith("studio_budget="):
            rec = dict(item.split("=") for item in line.split())
            if rec["studio_budget"] == "submit":
                budgets = []
            budgets.append((int(rec["local"]), int(rec["limit"]), int(rec["shared"])))
        elif line.startswith("studio_wait_ms="):
            wait = dict(item.split("=") for item in line.split())
        elif line.startswith("studio_samples_ms="):
            samples = list(map(float, line.split("=")[1].split(",")))
        elif line.startswith('{"api"'):
            draw = json.loads(line)
            if draw["api"] != "dxr" or len(samples) != draw["spp"]:
                raise ValueError("expected one DXR sample timing per requested spp")
            bursts = []
            start = None
            for i, ms in enumerate(samples + [0.0]):
                if ms >= threshold:
                    if start is None:
                        start = i
                elif start is not None:
                    bursts.append(dict(first=start+1, last=i, total_ms=sum(samples[start:i])))
                    start = None
            yield dict(file=draw["file"], gpu_ms=draw["gpu_ms"], median_ms=median(samples),
                       fence=wait, bursts=bursts, budget_samples=len(budgets),
                       min_headroom_bytes=min((limit-used for used,limit,_ in budgets),default=None),
                       shared_range_bytes=(max(b[2] for b in budgets)-min(b[2] for b in budgets)
                                           if budgets else None))
            samples, wait = [], {}
    if samples:
        raise ValueError("incomplete draw")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--threshold", type=float, default=100.0)
    args = parser.parse_args()
    if not args.threshold > 0:
        parser.error("threshold must be positive")
    for path in args.logs:
        with path.open(encoding="utf-8-sig") as log:
            for result in summarize(log, args.threshold):
                print(json.dumps(result))
