"""Compare identical per-pixel RNG streams on inline, ray-generation and SER paths."""
import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/multilight")
powers = root / "ser-powers.txt"
prefix = root / "ser"
levels = [[float(line.split()[3]) for line in (root/f"{f}.rt").read_text().splitlines()
           if line.startswith("material ") and " light " in line] for f in range(6)]
np.savetxt(powers, levels)
ref = np.stack([read_pfm(root/f"ref{f}.pfm") for f in range(6)]).astype(float)


def run(policy, backend, seed):
    cmd = ["build-agility/rt_dxr_agility", root/"0.rt", prefix, "4", str(seed), "8",
           "--sequence", powers, policy, "0.1"]
    if backend != "inline":
        cmd.append("--"+backend)
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    row = json.loads(prefix.with_suffix(".json").read_text())
    img = np.stack([read_pfm(root/f"ser{f}.pfm") for f in range(6)]).astype(float)
    assert np.isfinite(img).all()
    row.update(mode=policy+"/"+backend, mse=((img-ref)**2).mean(axis=(1, 2, 3)).tolist())
    return row, img


rows = []
rng = random.Random(43)
for seed in range(31, 40):
    cases = [(p, b) for p in ("adaptive", "partial") for b in ("inline", "raygen", "ser")]
    rng.shuffle(cases)
    outputs = {}
    for policy, backend in cases:
        row, img = run(policy, backend, seed)
        rows.append(row)
        outputs[policy, backend] = img
    for backend in ("inline", "raygen", "ser"):
        a, b = outputs["adaptive", backend], outputs["partial", backend]
        np.testing.assert_allclose(a[:5], b[:5], atol=2e-5, rtol=2e-5)
        assert np.max(abs(a[-1]-b[-1])) > .01
    for policy in ("adaptive", "partial"):
        np.testing.assert_allclose(outputs[policy, "raygen"], outputs[policy, "ser"], atol=2e-5, rtol=2e-5)
Path("out/dxr_ser.json").write_text(json.dumps(rows, indent=2)+"\n")
for mode in sorted({r["mode"] for r in rows}):
    group = [r for r in rows if r["mode"] == mode]
    us = np.array([r["gpu_dispatch_ms"]*1000/r["sequence_repeats"]/6 for r in group])
    err = np.mean([r["mse"] for r in group], axis=0)
    print(mode, np.round(np.percentile(us, [25, 50, 75]), 3), err.mean(), err[-1])
