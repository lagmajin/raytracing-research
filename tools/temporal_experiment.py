"""Synthetic temporal reuse with known integer motion and disocclusion masks."""
import argparse
import json
from pathlib import Path

import numpy as np

p = argparse.ArgumentParser()
p.add_argument("--trials", type=int, default=100)
p.add_argument("--out", default="out/temporal.json")
args = p.parse_args()
if args.trials < 2:
    p.error("at least two trials are required")
size, frames, shift, noise = 64, 12, 2, 0.2
y, x = np.mgrid[:size, :size]
background = 0.45 + 0.18*np.cos(2*np.pi*x/16)*np.cos(2*np.pi*y/32)
truth, masks = [], []
for t in range(frames):
    dx = (x-(16+shift*t)+size/2) % size-size/2
    dy = y-32
    mask = dx*dx+dy*dy < 10**2
    foreground = 0.8 + 0.12*np.cos(dx*0.7)*np.cos(dy*0.5)
    truth.append(np.where(mask, foreground, background))
    masks.append(mask)
rng = np.random.default_rng(7)
methods = ("fresh", "unwarped", "warp_no_reject", "warp_reject")
errors = {m: [] for m in methods}
for _ in range(args.trials):
    history = {}
    for t in range(frames):
        sample = truth[t]+rng.normal(0, noise, (size, size))
        if t == 0:
            for m in methods[1:]:
                history[m] = (sample.copy(), np.ones_like(sample))
        else:
            total, count = history["unwarped"]
            history["unwarped"] = (total+sample, count+1)
            for m in ("warp_no_reject", "warp_reject"):
                total, count = history[m]
                warped = np.where(masks[t], np.roll(total, shift, axis=1), total)
                weight = np.where(masks[t], np.roll(count, shift, axis=1), count)
                if m == "warp_reject":
                    valid = np.where(masks[t], np.roll(masks[t-1], shift, axis=1), ~masks[t-1])
                    warped = np.where(valid, warped, 0)
                    weight = np.where(valid, weight, 0)
                history[m] = (warped+sample, weight+1)
        if t == frames-1:
            errors["fresh"].append(float(np.mean((sample-truth[t])**2)))
            for m in methods[1:]:
                total, count = history[m]
                errors[m].append(float(np.mean((total/count-truth[t])**2)))
report = {"size": size, "frames": frames, "shift_pixels": shift, "noise_sigma": noise,
          "trials": args.trials, "last_frame_mean_mse": {m: float(np.mean(v)) for m, v in errors.items()}}
path = Path(args.out)
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(report, indent=2), encoding="utf-8")
print(json.dumps(report, indent=2))
