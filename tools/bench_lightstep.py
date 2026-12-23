import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/lightstep")


def frames(name):
    return np.stack([read_pfm(root / f"{name}{i}.pfm") for i in range(6)]).astype(float)


ref = frames("ref")
rng = random.Random(19)
runs = []
for seed in range(31, 40):
    policies = ["fresh", "keep", "reset", "scale", "scale-pair", "fresh-pair", "reset-pair"]
    rng.shuffle(policies)
    images = {}
    for policy in policies:
        args = ["0", "4", str(seed), "keep"] if policy == "fresh" else ["3", "2", str(seed), policy]
        if policy == "fresh-pair":
            args = ["0", "4", str(seed), "scale-pair"]
        data = subprocess.check_output(["build/rt_history", *args], text=True)
        stats = np.array([list(map(float, row.split())) for row in data.splitlines()])
        images[policy] = frames("img")
        err = images[policy] - ref
        assert np.isfinite(err).all()
        if policy.startswith("reset"):
            assert stats[3, 1] == 0 and stats[4, 1] > 0
        runs.append(dict(seed=seed, policy=policy, ms=stats[:, 0].tolist(),
                         reused=stats[:, 1].tolist(), bias=err.mean(axis=(1, 2, 3)).tolist(),
                         mse=(err**2).mean(axis=(1, 2, 3)).tolist()))
    assert np.array_equal(images["fresh-pair"][3], images["reset-pair"][3])
    assert np.array_equal(images["fresh"][3], images["reset"][3])
    assert np.array_equal(images["keep"][:3], images["scale"][:3])
    assert np.array_equal(images["keep"][:3], images["reset"][:3])
Path("out/lightstep.json").write_text(json.dumps(runs, indent=2)+"\n")
for name in sorted(policies):
    group = [r for r in runs if r["policy"] == name]
    ms = np.median([np.mean(r["ms"]) for r in group])
    mse = np.mean([r["mse"] for r in group], axis=0)
    bias = np.mean([r["bias"] for r in group], axis=0)
    print(name, ms, mse.mean(), mse[3:], bias[3:])
