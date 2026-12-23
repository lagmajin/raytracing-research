import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/multilight")


def frames(name):
    return np.stack([read_pfm(root / f"{name}{i}.pfm") for i in range(6)]).astype(float)


ref = frames("ref")
rng = random.Random(19)
runs = []
for seed in range(31, 40):
    configs = [(0, 0), (1, 0), (2, 0), (4, 0), (4, .02), (2, .02), (2, .1),
               (3, 0), (3, .02), (3, .1), (4, .1)]
    rng.shuffle(configs)
    images = {}
    for rank, tau in configs:
        key = f"{rank}/{tau}"
        data = subprocess.check_output(["build/rt_multilight", str(rank), str(seed), str(tau)], text=True)
        stats = np.array([list(map(float, row.split())) for row in data.splitlines()])
        images[key] = frames("img")
        err = images[key]-ref
        assert np.isfinite(err).all()
        runs.append(dict(seed=seed, mode=key, ms=stats[:, 0].tolist(),
                         shadow=stats[:, 1].tolist(), history_bytes=int(stats[0, 2]),
                         mse=(err**2).mean(axis=(1, 2, 3)).tolist()))
    assert np.array_equal(images["0/0"][0], images["4/0"][0])
    for tau in (0, .02, .1):
        np.testing.assert_allclose(images[f"3/{tau}"], images[f"4/{tau}"], rtol=1e-6, atol=1e-7)
        a, b = images[f"2/{tau}"], images[f"4/{tau}"]
        np.testing.assert_allclose(a[:5], b[:5], rtol=1e-6, atol=1e-7)
        assert np.max(abs(a[5]-b[5])) > .1
Path("out/multilight.json").write_text(json.dumps(runs, indent=2)+"\n")
for name in sorted(images):
    group = [r for r in runs if r["mode"] == name]
    ms = np.median([np.mean(r["ms"]) for r in group])
    mse = np.mean([r["mse"] for r in group], axis=0)
    print(name, round(ms, 4), round(np.mean([r["shadow"] for r in group])),
          group[0]["history_bytes"], mse.mean(), mse[:5].mean(), mse[3:])
