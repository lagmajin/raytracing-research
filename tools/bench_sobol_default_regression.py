import hashlib
import json
from pathlib import Path
import random
import statistics
import subprocess

root = Path("out/sobol-default-regression")
root.mkdir(parents=True, exist_ok=True)
order = random.Random(73)
results = []
for scene in ("cornell", "many_lights"):
    for spp in (1, 8, 64):
        for workers in (1, 4):
            for sampler in ("iid", "sobol"):
                rounds = []
                digest = None
                for trial in range(3):
                    modes = ["baseline", "current"]
                    order.shuffle(modes)
                    run = {}
                    for mode in modes:
                        exe = ("out/sobol-baseline-x64/rt_render.exe" if mode == "baseline"
                               else "build-x64/rt_render.exe")
                        path = root / "frame.pfm"
                        cmd = [exe, f"scenes/{scene}.rt", str(path), str(spp), "6201",
                               "6", "--workers", str(workers)]
                        if sampler == "sobol":
                            cmd += ["--camera-sobol", "--path-sobol"]
                        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                        stats = json.loads(Path(str(path)+".json").read_text())
                        h = hashlib.sha256(path.read_bytes()).hexdigest()
                        if digest is None:
                            digest = h
                        if digest != h:
                            raise ValueError("Default image mismatch")
                        run[mode] = stats["render_ms"]
                    rounds.append(run)
                results.append(dict(scene=scene, spp=spp, workers=workers, sampler=sampler,
                                    rounds=rounds))
Path("docs/measurements/sobol-default-regression.json").write_text(
    json.dumps(results, indent=2)+"\n", encoding="utf-8")
for r in results:
    a, b = (statistics.median(t[k] for t in r["rounds"]) for k in ("baseline", "current"))
    print(r["scene"], r["spp"], r["workers"], r["sampler"], round(b/a, 3))
