"""CPU visibility audit and spatial error spectrum proxy. Run from repository root."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, "tools")
from pfm import read_pfm

THIN = """size 128 96
camera 0 1.2 2  0 0 0  0 1 0  55
material white diffuse .7 .7 .7
material lamp light 50 50 50
quad white -5 0 5  10 0 0  0 0 -10
quad lamp -.12 1.6 -.52  .24 0 0  0 0 .24
quad white -.008 .35 -1.5 .016 0 0 0 0 3
"""


def render(scene, spp, seed, options, repeats=3):
    cmd = [sys.argv[1], scene, image, str(spp), str(seed), "4",
           "--workers", "16", "--tile", "16", "--resident", str(repeats), *options]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    stats = json.loads(Path(str(image)+".json").read_text())
    return read_pfm(image), stats


def cache(scene, spp, options):
    base, raw = render(scene, spp, 42, options)
    for bits in (3, 5, 7):
        flags = options + ["--visibility-bits", str(bits)]
        result, stats = render(scene, spp, 42, flags)
        audit, counts = render(scene, spp, 42, flags+["--visibility-audit"], 1)
        assert np.array_equal(result, audit)
        assert counts["shadow_rays"] == raw["shadow_rays"]
        assert stats["shadow_rays"]+counts["tile_reuse"] == raw["shadow_rays"]
        print(json.dumps(dict(scene=scene.stem, spp=spp, bits=bits, rays=raw["shadow_rays"],
                              reused=counts["tile_reuse"], leak=counts["tile_leak"], dark=counts["tile_dark"],
                              mse=float(((result-base)**2).mean()), maximum=float(abs(result-base).max()),
                              base_ms=raw["resident_ms"], cached_ms=stats["resident_ms"])), flush=True)


def sequence(scene):
    baseline = ["--camera-sobol", "--path-sobol"]
    ref, _ = render(scene, 256, 827, baseline, 1)
    for spp in (1, 4, 16):
        records = {"sobol": [], "z": []}
        for seed in range(42, 54):
            for mode in list(records)[::1 if seed % 2 else -1]:
                img, stats = render(scene, spp, seed, baseline if mode=="sobol" else ["--z-sampler"])
                records[mode].append((img, stats["resident_ms"]))
        for mode, rows in records.items():
            samples = np.stack([i for i, _ in rows])
            centered = samples - samples.mean(axis=0)
            adjacent = np.mean(centered[:, :, 1:] * centered[:, :, :-1])
            adjacent += np.mean(centered[:, 1:] * centered[:, :-1])
            error = samples-ref
            blocks = error.reshape(len(rows), ref.shape[0]//4, 4, ref.shape[1]//4, 4, 3).mean(axis=(2,4))
            print(json.dumps(dict(scene=scene.stem, spp=spp, mode=mode,
                                  ms=float(np.median([t for _, times in rows for t in times[1:]])),
                                  mse=float((error**2).mean()), block_mse=float((blocks**2).mean()),
                                  variance=float(samples.var(axis=0, ddof=1).mean()),
                                  neighbor=float(adjacent/(2*np.mean(centered**2))))), flush=True)


with tempfile.TemporaryDirectory() as folder:
    image = Path(folder)/"result.pfm"
    thin = Path(folder)/"thin.rt"
    thin.write_text(THIN)
    if sys.argv[2]=="cache":
        for case in (thin, Path("scenes/cornell.rt")):
            cache(case, 4, [])
        for room in ("bathroom", "kitchen"):
            cache(Path("out/interiors")/room/(room+".rt"), 1, ["--single8", "--interval8", "--bvh-lean"])
    elif sys.argv[2]=="z":
        for case in (thin, Path("scenes/cornell.rt")):
            sequence(case)
    else:
        raise SystemExit("expected cache or z")
