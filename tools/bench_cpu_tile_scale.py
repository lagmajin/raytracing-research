"""Fresh-process CPU worker/tile scaling sweep with exact PFM checks."""
from pathlib import Path
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import time

WORKERS = (1, 2, 4, 8, 16)
MODES = (("row", None), ("tile16", 16), ("tile32", 32))
REPEATS = 3
SEED = 71173
SIZE = 256
SPP = 4
DEPTH = 5
ROOT = Path("out/cpu-tile-scale")
ROOT.mkdir(parents=True, exist_ok=True)

terrain_source = Path("out/sah-large-terrain/terrain-384.rt")
if not terrain_source.exists():
    raise FileNotFoundError("Run tools/bench_sah_large_terrain.py first to generate terrain input")
terrain_scene = ROOT / "terrain-384-256.rt"
source_text = terrain_source.read_text(encoding="utf-8")
terrain_scene.write_text(source_text.replace("size 64 64", f"size {SIZE} {SIZE}", 1), encoding="utf-8")
scenes = {"cornell": Path("scenes/cornell_256.rt"), "terrain": terrain_scene}

rows = []
for name, scene in scenes.items():
    reference_bytes = None
    for repeat in range(REPEATS):
        configs = [(mode, workers, tile) for mode, tile in MODES for workers in WORKERS]
        random.Random(SEED + repeat * 31 + (0 if name == "cornell" else 1)).shuffle(configs)
        for mode, workers, tile in configs:
            image_path = ROOT / f"{name}-{repeat}-{mode}-{workers}.pfm"
            command = ["build/rt_render.exe", str(scene), str(image_path), str(SPP), "149", str(DEPTH),
                       "--camera-strata", "--sah", "--avx2", "--compact8", "--near-auto",
                       "--workers", str(workers)]
            if tile is not None:
                command += ["--tile", str(tile)]
            started = time.perf_counter()
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            wall_ms = (time.perf_counter() - started) * 1000
            image = image_path.read_bytes()
            digest = hashlib.sha256(image).hexdigest()
            if reference_bytes is None:
                reference_bytes = image
            if image != reference_bytes:
                raise AssertionError(f"PFM byte mismatch scene={name} repeat={repeat} mode={mode} workers={workers}")
            meta = json.loads(Path(str(image_path) + ".json").read_text(encoding="utf-8"))
            rows.append(dict(scene=name, repeat=repeat, mode=mode, tile=tile, workers=workers,
                             wall_ms=wall_ms, build_ms=meta["build_ms"], render_ms=meta["render_ms"],
                             worker_setup_ms=meta["worker_setup_ms"], image_sha256=digest,
                             exact_byte_match=True, primary_rays=meta["primary_rays"],
                             bounce_rays=meta["bounce_rays"], shadow_rays=meta["shadow_rays"],
                             box_tests=meta["box_tests"], primitive_tests=meta["primitive_tests"]))
            print(name, repeat, mode, workers, "render", round(meta["render_ms"], 2),
                  "wall", round(wall_ms, 1), flush=True)
        (ROOT / "raw.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")

summary = []
for name in scenes:
    for mode, _ in MODES:
        for workers in WORKERS:
            group = [r for r in rows if r["scene"] == name and r["mode"] == mode and r["workers"] == workers]
            summary.append(dict(scene=name, mode=mode, workers=workers,
                                **{key: statistics.median(r[key] for r in group)
                                   for key in ("render_ms", "wall_ms", "worker_setup_ms")}))
    base = {(r["scene"], r["workers"]): r["render_ms"] for r in summary if r["scene"] == name and r["mode"] == "row"}
    for row in summary:
        if row["scene"] == name:
            row["speedup_vs_row_1"] = base[(name, 1)] / row["render_ms"]
result = dict(scenes={name: str(path) for name, path in scenes.items()}, resolution=SIZE,
              spp=SPP, depth=DEPTH, seed=149, workers=WORKERS, modes=[m for m, _ in MODES],
              unsupported_tile_size=8, cli_tile_sizes_supported=[16, 32], repeats=REPEATS,
              logical_processors=os.cpu_count(), processor=platform.processor(),
              pfm_bytes_identical=True, rows=rows, summary=summary)
try:
    cpu = json.loads(subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Processor | Select-Object -First 1 Name,NumberOfCores,NumberOfLogicalProcessors | ConvertTo-Json -Compress"],
        text=True))
    result.update(cpu_model=cpu["Name"], physical_cores=cpu["NumberOfCores"],
                  logical_processors=cpu["NumberOfLogicalProcessors"])
except (OSError, subprocess.CalledProcessError, KeyError, json.JSONDecodeError):
    result["cpu_model_query_failed"] = True
Path("docs/measurements/cpu-tile-scale.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print("summary", summary)
