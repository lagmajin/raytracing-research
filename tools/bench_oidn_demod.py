"""Test approximate albedo demodulation of the emission-separated residual."""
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
    folder = Path("out/oidn-demod")/name
    folder.mkdir(parents=True, exist_ok=True)
    albedo, normal = folder/"albedo.raw", folder/"normal.raw"
    subprocess.run([os.environ.get("OIDN_GUIDES_EXE", "build/oidn_guides.exe"),
                    str(scene), str(albedo), str(normal)], check=True, stdout=subprocess.DEVNULL)
    alb = np.fromfile(albedo, "<f4").reshape(ref.shape).astype(float)
    env = os.environ.copy()
    env["PATH"] = str(OIDN.resolve())+os.pathsep+env.get("PATH", "")
    env["OIDN_NUM_THREADS"] = str(THREADS)
    env["OIDN_SET_AFFINITY"] = "0"
    rows = []
    for spp in (16, 64):
        for seed in SEEDS:
            raw = read_pfm(source/f"{spp}-{seed}.pfm")
            emission = folder/"emission.raw"
            subprocess.run([os.environ.get("OIDN_EMISSION_EXE", "build/oidn_emission.exe"),
                            str(scene), str(spp), str(seed), str(emission)],
                           check=True, stdout=subprocess.DEVNULL)
            em = np.fromfile(emission, "<f4").reshape(ref.shape).astype(float)
            if np.min(raw-em) < -1e-5:
                raise AssertionError("Emission exceeds beauty")
            residual = np.maximum(raw-em, 0)
            for floor in (None, .1, .3):
                scale = np.maximum(alb, floor) if floor is not None else np.ones_like(alb)
                inp, out = folder/"input.raw", folder/"output.raw"
                (residual/scale).astype("<f4").tofile(inp)
                timing = json.loads(subprocess.check_output(
                    ["out/oidn_probe.exe", str(inp), str(out), str(SIZE), str(SIZE), str(THREADS), "3"],
                    env=env, text=True))
                den = np.fromfile(out, "<f4").reshape(ref.shape).astype(float)*scale+em
                assert np.isfinite(den).all()
                rows.append(dict(scene=name, spp=spp, seed=seed, floor=floor,
                                 quality=quality(den, a, b, edge), oidn=timing))
        print(name, spp, "complete", flush=True)
    (folder/"results.json").write_text(json.dumps(rows, indent=1)+"\n", encoding="utf-8")


if __name__ == "__main__":
    for scene in ("cornell", "many_lights", "rough"):
        run(scene)
