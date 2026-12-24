"""Measure the bias/variance tradeoff of blending raw and emission-split OIDN."""
import json
import os
from pathlib import Path
import subprocess
import numpy as np
from bench_oidn import OIDN, SIZE, SEEDS, THREADS, prepare, references, quality
from reference import read_pfm


def run(name):
    scene, source = prepare(name)
    a, b = references(scene, source)
    ref = (a+b)*.5
    gradient = np.zeros(ref.shape[:2])
    gradient[1:] += np.sum((ref[1:]-ref[:-1])**2, axis=2)
    gradient[:, 1:] += np.sum((ref[:, 1:]-ref[:, :-1])**2, axis=2)
    edge = gradient >= np.quantile(gradient, .9)
    folder = Path("out/oidn-blend")/name
    folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PATH"] = str(OIDN.resolve())+os.pathsep+env.get("PATH", "")
    env["OIDN_NUM_THREADS"] = str(THREADS)
    env["OIDN_SET_AFFINITY"] = "0"
    rows = []
    for spp in (4, 16, 64):
        for seed in SEEDS:
            raw = read_pfm(source/f"{spp}-{seed}.pfm")
            ep = folder/"emission.raw"
            subprocess.run([os.environ.get("OIDN_EMISSION_EXE", "build/oidn_emission.exe"),
                            str(scene), str(spp), str(seed), str(ep)],
                           check=True, stdout=subprocess.DEVNULL)
            emission = np.fromfile(ep, "<f4").reshape(raw.shape).astype(float)
            if np.min(raw-emission) < -1e-5:
                raise AssertionError("Emission exceeds beauty")
            inp, out = folder/"input.raw", folder/"output.raw"
            np.maximum(raw-emission, 0).astype("<f4").tofile(inp)
            subprocess.run(["out/oidn_probe.exe", str(inp), str(out), str(SIZE), str(SIZE),
                            str(THREADS), "1"], env=env, check=True, stdout=subprocess.DEVNULL)
            den = np.fromfile(out, "<f4").reshape(raw.shape).astype(float)+emission
            delta = den-raw
            # Corrected MSE(alpha) = constant + linear*alpha + quadratic*alpha^2.
            linear = float(np.mean(delta*(2*raw-a-b)))
            quadratic = float(np.mean(delta**2))
            rows.append(dict(scene=name, spp=spp, seed=seed, linear=linear, quadratic=quadratic,
                quality={str(t): quality(raw+t*delta, a, b, edge) for t in (0., .25, .5, .75, 1.)}))
        print(name, spp, "complete", flush=True)
    (folder/"results.json").write_text(json.dumps(rows, indent=1)+"\n", encoding="utf-8")


if __name__ == "__main__":
    for scene in ("cornell", "many_lights", "rough"):
        run(scene)
