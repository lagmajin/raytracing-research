"""Run after multilight_refs.py. DXR timestamps cover repeated six-frame sequences and UAV barriers."""
import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/multilight")
powers = root / "powers.txt"
prefix = root / "gpu"
levels = [[float(line.split()[3]) for line in (root/f"{f}.rt").read_text().splitlines()
           if line.startswith("material ") and " light " in line] for f in range(6)]
np.savetxt(powers, levels)
ref = np.stack([read_pfm(root/f"ref{f}.pfm") for f in range(6)]).astype(float)


def run(policy, tau, seed):
    subprocess.run(["build/rt_dxr", root/"0.rt", prefix, "4", str(seed), "8",
                    "--sequence", powers, policy, str(tau)], check=True, stdout=subprocess.DEVNULL)
    row = json.loads(prefix.with_suffix(".json").read_text())
    images = np.stack([read_pfm(root/f"gpu{f}.pfm") for f in range(6)]).astype(float)
    assert np.isfinite(images).all()
    row.update(mode=f"{policy}/{tau}", mse=((images-ref)**2).mean(axis=(1, 2, 3)).tolist())
    return row, images


rng = random.Random(19)
rows = []
for seed in range(31, 40):
    cases = [(policy, tau) for policy in ("fresh", "adaptive", "full") for tau in (0, .1)]
    rng.shuffle(cases)
    outputs = {}
    for policy, tau in cases:
        row, img = run(policy, tau, seed)
        rows.append(row)
        outputs[policy, tau] = img
        if policy == "adaptive":
            assert row["ranks"] == [1, 1, 1, 2, 2, 3]
            assert row["prior_paths"] == [0, 4, 6, 0, 4, 0]
    for tau in (0, .1):
        a = outputs["adaptive", tau]
        np.testing.assert_array_equal(a[[0, 3, 5]], outputs["fresh", tau][[0, 3, 5]])
        np.testing.assert_allclose(a[:3], outputs["full", tau][:3], atol=1e-5, rtol=1e-5)

# Split to four distinct intensities without warning. No spare history slot.
try:
    np.savetxt(powers, levels[:4]+[[1, 2, 3, 4], [12]*4])
    fallback, a = run("adaptive", .1, 51)
    _, b = run("fresh", .1, 51)
    assert fallback["ranks"][-2:] == [0, 0]
    np.testing.assert_array_equal(a[4:], b[4:])
finally:
    np.savetxt(powers, levels)
Path("out/dxr_sequence.json").write_text(json.dumps(rows, indent=2)+"\n")
for mode in sorted({r["mode"] for r in rows}):
    group = [r for r in rows if r["mode"] == mode]
    ms = np.array([r["gpu_dispatch_ms"]/r["sequence_repeats"]/6 for r in group])
    err = np.mean([r["mse"] for r in group], axis=0)
    print(mode, np.round(np.percentile(ms, [25, 50, 75]), 6),
          round(np.mean([r["shadow_rays"]/r["sequence_repeats"]/6 for r in group])), err.mean(), err[3:])
