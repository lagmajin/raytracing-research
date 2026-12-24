import json
from pathlib import Path
import subprocess

root = Path("out/sobol-packet-profile")
root.mkdir(parents=True, exist_ok=True)
results = []
for scene in ("cornell", "rough", "many_lights"):
    for spp in (1, 8, 64):
        for mode in ("select", "first", "full"):
            path = root / "frame.pfm"
            subprocess.run([
                "build-x64/rt_render.exe", f"scenes/{scene}.rt", str(path), str(spp),
                "6201", "6", "--camera-sobol", "--path-sobol-packet", "--path-mode", mode,
                "--sobol-packet-profile"
            ], check=True, stdout=subprocess.DEVNULL)
            stats = json.loads(Path(str(path)+".json").read_text())
            packets, used = stats["sobol_packets"], stats["sobol_used_lanes"]
            results.append(dict(scene=scene, spp=spp, mode=mode, packets=packets,
                                generated=8*packets, used=used, unused=8*packets-used))
Path("docs/measurements/sobol-packet-profile.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")
