"""Profile and render a converted 1080p interior on DXR or Vulkan."""
import argparse
import hashlib
import json
import subprocess
import tempfile
import time
from pathlib import Path
from statistics import mean

import numpy as np
from PIL import Image

from room_ray_lod import draw, out, read_pfm

from resident_lod import MODES, Session

CACHE = out / "lod-profiles"


def display(x):
    z = np.maximum(x, 0)
    return ((z/(1+z))**(1/2.2)*255).round().astype(np.uint8)


def select(metrics):
    base = metrics["default"]
    candidates = []
    for name, row in metrics.items():
        times = row["ms"]
        # Require a win in each direction and a 5% margin overall.
        row["safe"] = (row["mse"] <= base["mse"]*1.01 and
                       row["mae8"] <= 1 and row["p99"] <= 8)
        if (row["safe"] and len(times)==len(base["ms"])==2 and
                all(0 < t < b for t,b in zip(times,base["ms"])) and
                mean(times) <= .95*mean(base["ms"])):
            candidates.append(name)
    return min(candidates, key=lambda m: mean(metrics[m]["ms"]), default="default")


def evaluate(rows, path):
    ref = read_pfm(path("ref"))
    base = display(read_pfm(path("default"))).astype(np.int16)
    metrics = {}
    for mode in MODES:
        x = read_pfm(path(mode))
        error = abs(display(x) - base)
        metrics[mode] = dict(ms=[r["ms"] for r in rows if r["mode"]==mode],
                             mse=float(np.mean((x-ref)**2)), mae8=float(error.mean()),
                             p99=float(np.percentile(error,99)))
    return dict(winner=select(metrics), metrics=metrics)


def confirm(data, baseline, selected):
    """Discard a fast pilot if either direction loses on a fresh pair."""
    candidate = data["winner"]
    data["pilot"] = candidate
    data["confirmation"] = {"default":baseline,"candidate":selected}
    if candidate != "default":
        ok = (len(baseline)==len(selected)==2 and
              all(0 < a < b for a,b in zip(selected,baseline)) and
              mean(selected) <= .95*mean(baseline))
        if not ok:
            data["winner"] = "default"


def identity(api, scene):
    # No cross-device reuse on ambiguous multi-adapter hosts.
    try:
        devices = subprocess.check_output(
            ["nvidia-smi","--query-gpu=name,uuid,driver_version","--format=csv,noheader"],
            text=True, timeout=5).strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        return None
    if len(devices)!=1:
        return None
    h = hashlib.sha256((api+devices[0]).encode())
    build = Path("build-hybrid-preview-"+api)
    assets = set()
    for line in scene.read_text(encoding="utf-8-sig").splitlines():
        w = line.split()
        if not w or w[0].startswith("#"):
            continue
        if w[0] in ("obj","albedo-map"):
            assets.add(scene.parent/w[2])
        elif w[0] not in ("size","camera","material","quad"):
            return None
    for f in sorted(assets):
        stat = f.stat()
        h.update(str((f.resolve(),stat.st_size,stat.st_mtime_ns)).encode())
    files = [scene, Path(__file__), Path(__file__).with_name("resident_lod.py"), Path(__file__).with_name("room_ray_lod.py")]
    if api=="dxr":
        files += [build/"Release/rt_dxr.exe"]
        files += [build/("pathtrace.dxil"+s) for s in ("",".checker",".checker.local")]
    else:
        files += [build/"Release/rt_nri_vk_gbuffer_probe.exe"]
        files += sorted((build/"nri-shaders").glob("nri_hybrid_direct_shadow.comp*.spv"))
        files += [build/"nri-shaders"/("nri_gbuffer."+s+".spv") for s in ("vert","frag")]
    for f in files:
        h.update(f.read_bytes())
    return CACHE/(h.hexdigest()+".json")


def save(profile, data):
    if profile is None:
        return
    CACHE.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CACHE, mode="w", delete=False) as f:
        json.dump(dict(when=time.time(), **data), f, allow_nan=False)
    Path(f.name).replace(profile)


def cached(profile):
    if profile and profile.exists():
        try:
            data = json.loads(profile.read_text())
            if 0 <= time.time()-data["when"] < 86400 and data["winner"] in MODES:
                return data["winner"]
        except (ValueError, KeyError, TypeError):
            pass
    return None


def tune(session):
    # Frame zero clears the accumulated mean. Measure both sweep directions,
    # keeping only the first image of each mode. Confirmation needs no pixels.
    start = time.perf_counter()
    ref_ms = session.measure("ref", True)
    sweep = time.perf_counter()
    rows = []
    for i,name in enumerate(MODES+MODES[::-1]):
        rows.append(dict(mode=name,ms=session.measure(name,i<len(MODES))))
    sweep_seconds = time.perf_counter()-sweep
    data = evaluate(rows,session.path)
    candidate = data["winner"]
    if candidate != "default":
        pairs = {"default":[],candidate:[]}
        for name in ("default",candidate,candidate,"default"):
            pairs[name].append(session.measure(name))
        confirm(data,pairs["default"],pairs[candidate])
    data.update(ref_ms=ref_ms,sweep_seconds=sweep_seconds,
                tune_seconds=time.perf_counter()-start)
    return data


def render(api, scene, target, refresh=False):
    profile = identity(api,scene)
    mode = None if refresh else cached(profile)
    hit = mode is not None
    if mode is None:
        with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as session:
            data = tune(session)
            mode = data["winner"]
            # The exact requested image already exists from the forward sweep.
            import shutil
            shutil.copyfile(session.path(mode),target)
            x = read_pfm(target)
            ms = data["metrics"][mode]["ms"][0]
        save(profile,data)
    else:
        x, ms = draw(api,None,mode,True,scene=scene,target=target)
    Image.fromarray(display(x)).save(target.with_suffix(".png"))
    return dict(mode=mode, cache_hit=hit, ms=ms,
                tune_seconds=0 if hit else data["tune_seconds"])


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=("dxr","vulkan"))
    parser.add_argument("scene",type=Path)
    parser.add_argument("target",type=Path)
    parser.add_argument("--refresh",action="store_true")
    args = parser.parse_args()
    if args.target.suffix.lower()!=".pfm":
        parser.error("expected .pfm output")
    print(json.dumps(render(**vars(args))))
