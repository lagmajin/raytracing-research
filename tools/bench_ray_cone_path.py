"""Compare DXR checker mip selection against independent fixed-mip references."""
import argparse
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from bench_restir_gpu import read_pfm


def equal_quality(rows, targets=(16, 64, 128)):
    """Compare measured points to fixed-mip targets using paired seed errors."""
    if not rows:
        raise ValueError("No measurements")
    seeds = sorted({r["seed"] for r in rows})
    lookup = {(r["mode"], r["spp"], r["seed"]): r for r in rows}
    spp_values = sorted({r["spp"] for r in rows})
    if len(lookup) != len(rows) or any((m, n, s) not in lookup
            for m in ("fixed", "cone") for n in spp_values for s in seeds):
        raise ValueError("Measurements must contain one paired row per mode, spp and seed")
    rng = np.random.default_rng(44091)
    draws = rng.integers(0, len(seeds), size=(4000, len(seeds)))
    result = {}
    for target in targets:
        if target not in spp_values:
            continue
        baseline = np.array([lookup["fixed", target, s]["mse_cross"] for s in seeds])
        candidates = {}
        for spp in spp_values:
            group = [lookup["cone", spp, s] for s in seeds]
            delta = np.array([r["mse_cross"] for r in group]) - baseline
            ci = np.quantile(delta[draws].mean(axis=1), [.025, .975])
            candidates[str(spp)] = dict(mse_delta=float(delta.mean()),
                paired_bootstrap_95=ci.tolist(),
                gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                resident_wall_ms=float(np.median([r["resident_wall_ms"] for r in group])))
        base_group = [lookup["fixed", target, s] for s in seeds]
        nominal = [k for k, v in candidates.items() if v["mse_delta"] <= 0]
        supported = [k for k, v in candidates.items() if v["paired_bootstrap_95"][1] <= 0]
        fastest = lambda keys: min(keys, key=lambda k: candidates[k]["gpu_ms"]) if keys else None
        result[str(target)] = dict(
            fixed_gpu_ms=float(np.median([r["gpu_ms"] for r in base_group])),
            fixed_resident_wall_ms=float(np.median([r["resident_wall_ms"] for r in base_group])),
            nominal_fastest_cone_spp=fastest(nominal),
            bootstrap_supported_fastest_cone_spp=fastest(supported), candidates=candidates)
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--exe", default="build-agility/rt_dxr.exe")
    p.add_argument("--scenes", nargs="+", default=["scenes/checker_grazing.rt", "scenes/specular.rt"])
    p.add_argument("--spp", nargs="+", type=int, default=[1, 16, 64])
    p.add_argument("--reference-spp", type=int, default=1024)
    p.add_argument("--seeds", type=int, default=3)
    p.add_argument("--seed-start", type=int, default=101)
    p.add_argument("--reference-seed", type=int, default=900001)
    p.add_argument("--resident", type=int, default=5)
    p.add_argument("--motion", type=float, default=0, help="Translate camera and target along X by this distance")
    p.add_argument("--cache", type=Path, help="Resume renders from a directory keyed by executable, shader and scene")
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    if min(*a.spp, a.reference_spp, a.seeds, a.resident) < 1:
        p.error("Counts must be positive")
    results = []
    build_key = b""
    if a.cache:
        exe = Path(a.exe)
        shader = exe.parent / "pathtrace.dxil.nostats.checker"
        build_key = hashlib.sha256(exe.read_bytes() + shader.read_bytes()).digest()
        gpu_key = subprocess.check_output(["nvidia-smi", "--query-gpu=uuid,driver_version",
                                           "--format=csv,noheader"], stderr=subprocess.PIPE)
        build_key = hashlib.sha256(build_key + gpu_key).digest()
        a.cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ray-cone-path-") as tmp:
        image = Path(tmp) / "image.pfm"

        def render(scene, mode, spp, seed, resident):
            key = hashlib.sha256(build_key + Path(scene).read_bytes() +
                repr((mode, spp, seed, resident)).encode()).hexdigest()
            cache = a.cache / (key + ".npz") if a.cache else None
            if cache and cache.exists():
                with np.load(cache, allow_pickle=False) as saved:
                    meta = json.loads(str(saved["meta"]))
                    return saved["pixels"], meta["stats"], np.asarray(meta["times"]), meta["wall"]
            cmd = [a.exe, scene, str(image), str(spp), str(seed), "4", "--no-stats",
                   "--static-no-stats", "--checker", mode, "--camera-iid"]
            if resident:
                cmd += ["--resident", str(resident)]
            start = time.perf_counter()
            for attempt in range(5):
                run = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                if run.returncode == 0:
                    break
                if "No hardware adapter with DXR 1.1" not in run.stderr or attempt == 4:
                    raise RuntimeError(f"Render failed ({run.returncode}): {run.stderr}")
                time.sleep(2 ** attempt)
            wall = 1000 * (time.perf_counter() - start)
            pixels = read_pfm(image)
            if not np.isfinite(pixels).all():
                raise ValueError("Nonfinite image")
            stats = json.loads(Path(str(image) + ".json").read_text())
            times = np.asarray(stats["resident_ms"], dtype=float)
            if cache:
                temp = cache.with_suffix(".tmp")
                with temp.open("wb") as f:
                    np.savez(f, pixels=pixels, meta=json.dumps(dict(stats=stats, times=times.tolist(), wall=wall)))
                temp.replace(cache)
            return pixels, stats, times, wall

        for scene in a.scenes:
            ra, _, _, _ = render(scene, "fixed", a.reference_spp, a.reference_seed, 0)
            rb, _, _, _ = render(scene, "fixed", a.reference_spp, a.reference_seed+1, 0)
            ca, _, _, _ = render(scene, "cone", a.reference_spp, a.reference_seed+2, 0)
            cb, _, _, _ = render(scene, "cone", a.reference_spp, a.reference_seed+3, 0)
            motion_scene = None
            if a.motion:
                lines = Path(scene).read_text(encoding="utf-8").splitlines()
                for i, line in enumerate(lines):
                    fields = line.split()
                    if fields and fields[0] == "camera":
                        fields[1] = str(float(fields[1]) + a.motion)
                        fields[4] = str(float(fields[4]) + a.motion)
                        lines[i] = " ".join(fields)
                        break
                else:
                    raise ValueError("Missing camera")
                motion_scene = str(Path(tmp) / "moved.rt")
                Path(motion_scene).write_text("\n".join(lines) + "\n", encoding="utf-8")
                ma, _, _, _ = render(motion_scene, "fixed", a.reference_spp, a.reference_seed, 0)
                mb, _, _, _ = render(motion_scene, "fixed", a.reference_spp, a.reference_seed+1, 0)
            rows = []
            for spp in a.spp:
                for seed in range(a.seed_start, a.seed_start + a.seeds):
                    for mode in (["fixed", "cone"] if seed % 2 else ["cone", "fixed"]):
                        im, stats, times, wall = render(scene, mode, spp, seed, a.resident)
                        if times.shape != (a.resident, 2):
                            raise ValueError("Missing resident timings")
                        rows.append(dict(mode=mode, spp=spp, seed=seed,
                            gpu_ms=float(np.median(times[:, 0])),
                            resident_wall_ms=float(np.median(times[:, 1])),
                            process_ms=wall, mse_cross=float(np.mean((im-ra)*(im-rb))),
                            mean=float(im.mean()), adapter=stats["adapter"],
                            texture_bytes=stats["checker_mip_bytes"]))
                        if motion_scene:
                            moved, _, _, _ = render(motion_scene, mode, spp, seed, 0)
                            # Screen-space temporal error, with true image change removed.
                            change = moved-im
                            rows[-1]["temporal_mse_cross"] = float(np.mean(
                                (change-(ma-ra))*(change-(mb-rb))))
            summary = {}
            for spp in a.spp:
                for mode in ("fixed", "cone"):
                    group = [r for r in rows if r["spp"] == spp and r["mode"] == mode]
                    summary[f"{mode}_{spp}"] = dict(
                        gpu_ms=float(np.median([r["gpu_ms"] for r in group])),
                        resident_wall_ms=float(np.median([r["resident_wall_ms"] for r in group])),
                        process_ms=float(np.median([r["process_ms"] for r in group])),
                        mse_cross=float(np.mean([r["mse_cross"] for r in group])))
                    if motion_scene:
                        summary[f"{mode}_{spp}"]["temporal_mse_cross"] = float(
                            np.mean([r["temporal_mse_cross"] for r in group]))
                if motion_scene:
                    by_seed = {mode: {r["seed"]: r["temporal_mse_cross"] for r in rows
                                      if r["spp"] == spp and r["mode"] == mode}
                               for mode in ("fixed", "cone")}
                    paired = np.array([by_seed["fixed"][seed] - by_seed["cone"][seed]
                                       for seed in sorted(by_seed["fixed"])])
                    rng = np.random.default_rng(6201 + spp)
                    draws = rng.integers(0, len(paired), size=(20000, len(paired)))
                    ci = np.quantile(paired[draws].mean(axis=1), [.025, .975])
                    summary[f"temporal_delta_{spp}"] = dict(
                        definition="fixed temporal MSE - cone temporal MSE; positive favors cone",
                        mean=float(paired.mean()), median=float(np.median(paired)),
                        paired_bootstrap_95=ci.tolist(), cone_better_seeds=int(np.count_nonzero(paired > 0)),
                        seeds=len(paired))
            results.append(dict(scene=scene, reference_noise_mse=float(np.mean((ra-rb)**2)/4),
                                reference_energy=float(np.mean(ra*rb)),
                                cone_bias_mse_cross=float(np.mean((ca-ra)*(cb-rb))),
                                cone_mean_difference=float(np.mean((ca+cb-ra-rb)/2)),
                                summary=summary, equal_quality=equal_quality(rows), rows=rows))
    a.output.write_text(json.dumps(dict(reference_spp=a.reference_spp, reference_seed=a.reference_seed,
        seed_start=a.seed_start, depth=4, motion=a.motion,
        resident=a.resident, results=results), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
