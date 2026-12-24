"""DXR shadow roulette sweep against two independent Mitsuba references."""
import argparse
import json
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from reference import read_pfm

ROOT = Path(__file__).resolve().parents[1]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build", type=Path, default=ROOT / "build-dxr-3060-fixed")
    p.add_argument("--out", type=Path, default=ROOT / "out/dxr3060-shadow")
    p.add_argument("--refs", type=Path, default=ROOT / "out/dxr3060-shadow-refs")
    p.add_argument("--scenes", choices=["cornell", "many_lights"], nargs="+", default=["cornell", "many_lights"])
    p.add_argument("--spp", type=int, nargs="+", default=[16, 64, 256])
    p.add_argument("--seeds", type=int, nargs="+", default=[701, 702, 703, 704, 705])
    p.add_argument("--taus", type=float, nargs="+", default=[0.02, 0.1, 0.5])
    p.add_argument("--repeats", type=int, default=5)
    args = p.parse_args()
    if min(args.spp + [args.repeats] + args.taus) <= 0:
        p.error("positive spp, repeats and thresholds required")
    out, refs, build = args.out.resolve(), args.refs.resolve(), args.build.resolve()
    out.mkdir(parents=True, exist_ok=True)
    refs.mkdir(parents=True, exist_ok=True)
    modes = {"zero": []}
    modes.update({f"q{tau:g}": ["--shadow-roulette", str(tau)] for tau in args.taus})
    rows, cold = [], []
    rng = random.Random(53)
    for name in args.scenes:
        scene = ROOT / "scenes" / (name + ".rt")
        paths = [refs / f"{name}-{seed}.pfm" for seed in (19, 9019)]
        for path, seed in zip(paths, (19, 9019)):
            if not path.exists():
                subprocess.run([sys.executable, str(ROOT / "tools/reference.py"), "render", str(scene),
                                str(path), "--spp", "4096", "--depth", "8", "--seed", str(seed)], check=True)
        a, b = [read_pfm(path).astype(float) for path in paths]
        floor = float(np.mean((a-b)**2) / 4)
        for spp in args.spp:
            for j, seed in enumerate(args.seeds):
                order = list(modes)
                rng.shuffle(order)
                for mode in order:
                    image = out / "render.pfm"
                    cmd = [str(build / "rt_dxr.exe"), str(scene), str(image), str(spp), str(seed), "8", *modes[mode]]
                    # A single process measures cold end-to-end wall time separately.
                    if j == 0:
                        start = time.perf_counter()
                        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
                        wall = (time.perf_counter()-start)*1000
                        meta = json.loads(Path(str(image)+".json").read_text())
                        cold.append(dict(scene=name, spp=spp, mode=mode, process_ms=wall,
                                         first_gpu_ms=meta["gpu_dispatch_ms"], pso_ms=meta["pso_ms"],
                                         as_ms=meta["gpu_as_build_ms"]))
                    start = time.perf_counter()
                    subprocess.run(cmd + ["--resident", str(args.repeats)], check=True, stdout=subprocess.DEVNULL)
                    process = (time.perf_counter()-start)*1000
                    meta = json.loads(Path(str(image)+".json").read_text())
                    img = read_pfm(image).astype(float)
                    assert np.isfinite(img).all() and meta["stats_enabled"]
                    rows.append(dict(scene=name, spp=spp, seed=seed, mode=mode, order=order,
                        reference_floor=floor, corrected_mse=float(np.mean((img-a)*(img-b))),
                        mean_rgb_error=((img-(a+b)*.5).mean(axis=(0,1))).tolist(),
                        shadow_rays=meta["shadow_rays"], bounce_rays=meta["bounce_rays"],
                        initial_gpu_ms=meta["gpu_dispatch_ms"], process_ms=process,
                        gpu_ms=[x[0] for x in meta["resident_ms"]],
                        submit_wall_ms=[x[1] for x in meta["resident_ms"]]))
                (out / "results.json").write_text(json.dumps(dict(cold=cold, rows=rows), indent=1)+"\n")
            print(name, spp, "done", flush=True)
    for name in args.scenes:
        print(name)
        summary = {}
        for mode in modes:
            points = []
            for spp in sorted(args.spp):
                g = [r for r in rows if (r["scene"],r["mode"],r["spp"]) == (name,mode,spp)]
                ms = statistics.median(x for r in g for x in r["gpu_ms"])
                mse = statistics.mean(r["corrected_mse"] for r in g)
                points.append((spp, ms, mse))
            summary[mode] = points
            print(mode, [(spp,round(ms,4),round(mse,7)) for spp,ms,mse in points])
        baseline = summary["zero"]
        target = min(baseline, key=lambda x: abs(x[0]-64))
        for mode, points in list(summary.items())[1:]:
            times, errors = np.array([(x[1],x[2]) for x in points]).T
            equal_time = float(np.interp(target[1],times,errors)) if np.all(np.diff(times)>0) and times[0]<=target[1]<=times[-1] else None
            equal_mse = float(np.interp(target[2],errors[::-1],times[::-1])) if np.all(np.diff(errors)<0) and errors[-1]<=target[2]<=errors[0] else None
            print(mode, "target", target, "equal-time MSE", equal_time, "equal-MSE ms", equal_mse)


if __name__ == "__main__":
    main()
