"""End-to-end binned SAH sweep on a large mixed triangle/light scene."""
from pathlib import Path
import hashlib
import json
import random
import statistics
import subprocess
import time

import numpy as np

ROOT = Path("out/sah-large-terrain")
N = 384
BINS = (4, 8, 16, 32)
REPEATS = 7
SEED = 20261224
ROOT.mkdir(parents=True, exist_ok=True)

base = Path("scenes/many_lights.rt").read_text(encoding="utf-8")
x, z = np.meshgrid(np.linspace(-3.8, 3.8, N + 1), np.linspace(3.8, -3.8, N + 1))
y = .065 * np.sin(4*x + z) * np.cos(5*z) + .025 * np.sin(9*x - 3*z)
grid = np.round(np.stack((x, y, z), axis=-1) * 2**18) / 2**18
a, b, c, d = (p.reshape(-1, 3) for p in (grid[:-1, :-1], grid[:-1, 1:], grid[1:, :-1], grid[1:, 1:]))
triangles = np.vstack((np.hstack((a, b-a, c-a)), np.hstack((d, c-d, b-d))))
scene = ROOT / "terrain-384.rt"
with scene.open("w", encoding="utf-8", newline="\n") as stream:
    for line in base.splitlines():
        if line.startswith("quad floor "):
            np.savetxt(stream, triangles, fmt="triangle floor " + " ".join(["%.17g"] * 9))
        else:
            stream.write(line + "\n")

rows = []
reference_bytes = None
reference_hash = None
for repeat in range(REPEATS):
    order = list(BINS)
    random.Random(SEED + repeat).shuffle(order)
    for bins in order:
        image_path = ROOT / "frame.pfm"
        command = ["build/rt_render.exe", str(scene), str(image_path), "4", "149", "5",
                   "--camera-strata", "--sah-bins", str(bins), "--avx2", "--near-auto"]
        start = time.perf_counter()
        subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
        wall_ms = (time.perf_counter() - start) * 1000
        meta = json.loads(Path(str(image_path) + ".json").read_text(encoding="utf-8"))
        image_bytes = image_path.read_bytes()
        image_hash = hashlib.sha256(image_bytes).hexdigest()
        if reference_bytes is None:
            reference_bytes, reference_hash = image_bytes, image_hash
            (ROOT / "reference.pfm").write_bytes(image_bytes)
        elif image_bytes != reference_bytes:
            raise AssertionError(f"PFM bytes differ for bins={bins}, repeat={repeat}")
        rows.append(dict(repeat=repeat, order=order, bins=bins, wall_ms=wall_ms,
                         build_ms=meta["build_ms"], custom_build_ms=meta["custom_build_ms"],
                         render_ms=meta["render_ms"], image_sha256=image_hash,
                         image_bytes_exact=True, node_count=meta["node_count"],
                         bvh_active_bytes=meta["bvh_active_bytes"], packed_count=meta["packed_count"],
                         box_tests=meta["box_tests"], primitive_tests=meta["primitive_tests"],
                         primary_rays=meta["primary_rays"], bounce_rays=meta["bounce_rays"],
                         shadow_rays=meta["shadow_rays"]))
        print("bins", bins, "repeat", repeat, "wall", round(wall_ms, 1),
              "build", round(meta["build_ms"], 2), "render", round(meta["render_ms"], 2), flush=True)
    (ROOT / "raw.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")

summary = []
for bins in BINS:
    group = [row for row in rows if row["bins"] == bins]
    summary.append(dict(bins=bins,
                        **{key: statistics.median(row[key] for row in group)
                           for key in ("wall_ms", "build_ms", "custom_build_ms", "render_ms",
                                       "node_count", "bvh_active_bytes", "packed_count",
                                       "box_tests", "primitive_tests")},
                        exact_byte_match=all(row["image_sha256"] == reference_hash for row in group)))
result = dict(scene=str(scene), triangle_count=int(len(triangles)), bins=BINS, repeats=REPEATS,
              spp=4, max_depth=5, seed=149, image_sha256=reference_hash,
              summary=summary, rows=rows)
Path("docs/measurements/sah-large-terrain.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print("summary", summary)
