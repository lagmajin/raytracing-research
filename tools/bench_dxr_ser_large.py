"""Larger SER timing probe. Compare output against the paired raygen run only."""
import json
import random
import subprocess
from pathlib import Path

import numpy as np
from reference import read_pfm

root = Path("out/multilight")
scene = root/"large.rt"
scene.write_text((root/"0.rt").read_text().replace("size 64 64", "size 512 512"))
prefix = root/"large"
rows = []
rng = random.Random(19)
for seed in range(31, 40):
    cases = ["raygen", "ser"]
    rng.shuffle(cases)
    images = []
    for mode in cases:
        subprocess.run(["build-agility/rt_dxr_agility", scene, prefix, "4", str(seed), "8",
                        "--sequence", root/"ser-powers.txt", "partial", "0.1", "--"+mode],
                       check=True, stdout=subprocess.DEVNULL)
        row = json.loads(prefix.with_suffix(".json").read_text())
        assert row["sequence_repeats"] == 1
        rows.append(row)
        images.append(np.stack([read_pfm(root/f"large{i}.pfm") for i in range(6)]))
    assert images[0].shape == (6, 512, 512, 3)
    np.testing.assert_allclose(*images, atol=2e-5, rtol=2e-5)
Path("out/dxr_ser_large.json").write_text(json.dumps(rows, indent=2)+"\n")
for name in sorted({r["backend"] for r in rows}):
    print(name, np.percentile([r["gpu_dispatch_ms"]/6 for r in rows if r["backend"] == name], [25,50,75]))
