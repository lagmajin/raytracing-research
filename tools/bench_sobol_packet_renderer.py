import hashlib
import json
from pathlib import Path
import random
import subprocess
import time

root = Path("out/sobol-packet-renderer")
root.mkdir(parents=True, exist_ok=True)
order = random.Random(72)
results = []
cases = [(scene, spp, workers, "full")
         for scene in ("cornell", "rough", "many_lights")
         for spp in (1, 8, 64) for workers in (1, 4)]
cases += [("cornell", spp, 1, mode) for spp in (8, 64) for mode in ("select", "first")]
for scene, spp, workers, mode in cases:
    rounds = []
    expected = None
    for trial in range(3):
        modes = [False, True]
        order.shuffle(modes)
        run = {}
        for packet in modes:
            path = root / "frame.pfm"
            cmd = ["build-x64/rt_render.exe", f"scenes/{scene}.rt", str(path),
                   str(spp), "6201", "6", "--camera-sobol", "--workers", str(workers),
                   "--path-sobol-packet" if packet else "--path-sobol",
                   "--path-mode", mode]
            start = time.perf_counter()
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            wall = (time.perf_counter()-start)*1000
            stats = json.loads(Path(str(path)+".json").read_text())
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if expected is None:
                expected = digest
            if digest != expected:
                raise ValueError(f"Image mismatch: {scene} {spp} {workers} {mode}")
            if packet and not stats["sobol_packet"]:
                raise RuntimeError("AVX2 packet fallback: benchmark requires AVX2")
            run["packet" if packet else "scalar"] = dict(render_ms=stats["render_ms"], wall_ms=wall)
        rounds.append(run)
    results.append(dict(scene=scene, spp=spp, workers=workers, mode=mode, rounds=rounds))
Path("docs/measurements/sobol-packet-renderer.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")
import statistics
for r in results:
    med = [statistics.median(t[k]["render_ms"] for t in r["rounds"])
           for k in ("scalar", "packet")]
    print(r["scene"], r["spp"], r["workers"], r["mode"],
          *(round(v, 3) for v in med), "ratio", round(med[1]/med[0], 3))
