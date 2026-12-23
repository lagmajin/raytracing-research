"""Replay fixed-budget tile allocation on saved 36-light renders."""
import json
from pathlib import Path
import numpy as np

root = Path("out/light36")
ref = np.mean([np.load(root / f"mi-{s}.npy").astype(float) for s in (632, 914)], axis=0)
assert ref.shape == (64, 64, 3)
results = []
for device in ("cpu", "gpu"):
    def read(n, seed):
        return np.load(root / f"curve-{device}-cv{n}-{seed}.npy").astype(float)

    # Two independent pilot images. No reference or evaluated seed in ranking.
    score = ((read(4, 1201) - read(4, 1303)) ** 2).mean(axis=2)
    for tile in (1, 4, 8, 16):
        count = 64 // tile
        scores = score.reshape(count, tile, count, tile).mean(axis=(1, 3))
        order = np.argsort(-scores.ravel(), kind="stable")
        mask = np.zeros(count * count, dtype=bool)
        mask[order[:order.size // 3]] = True
        mask = mask.reshape(count, count).repeat(tile, 0).repeat(tile, 1)
        assert (4 + 12 * mask.mean()) <= 8
        # Exchange two 8->4 reductions for one 8->16 increase only if
        # the predicted MSE (variance proportional to 1/n) decreases.
        budget = np.full(order.size, 8)
        for i in range(order.size // 3):
            hi = order[i]
            lo = order[::-1][2*i:2*i+2]
            if scores.flat[hi] <= 2 * scores.ravel()[lo].sum():
                break
            budget[hi], budget[lo] = 16, 4
        assert budget.mean() == 8
        plan = budget.reshape(count, count).repeat(tile, 0).repeat(tile, 1)
        for seed in (1451, 1549, 1613, 1741, 1871, 1999):
            mixed = np.where(mask[..., None], read(16, seed), read(4, seed))
            gated = np.where((plan == 8)[..., None], read(8, seed), mixed)
            for mode, img in (("uniform", read(8, seed)), ("adaptive", mixed), ("gated", gated)):
                row = dict(device=device, tile=tile, seed=seed, mode=mode,
                           spp=8 if mode != "adaptive" else 4 + 12 * mask.mean())
                for name, y in (("full", 0), ("lower", 22)):
                    row[name] = np.linalg.norm((img-ref)[y:]) / np.linalg.norm(ref[y:])
                results.append(row)
        for mode in ("uniform", "adaptive", "gated"):
            rows = [r for r in results if r["device"] == device and r["tile"] == tile and r["mode"] == mode]
            print(device, tile, mode, rows[0]["spp"], *[round(100*np.mean([r[k] for r in rows]), 3)
                                                       for k in ("full", "lower")])
(root / "tiles.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n")
