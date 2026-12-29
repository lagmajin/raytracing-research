"""Profile and render a converted 1080p interior on DXR or Vulkan."""
import argparse
import hashlib
import shutil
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
from lod_revisit import DAY, eligible, passive_visit, revisit, survives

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
                       row["mae8"] <= 1 and
                       (row["tail8"] < .01 if "tail8" in row else row["p99"] <= 8))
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


def identity(api, scene, view=None):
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
        h.update(str(f.resolve()).encode())
        with f.open("rb") as src:
            for block in iter(lambda:src.read(1024*1024),b""):
                h.update(block)
    files = [scene, Path(__file__), Path(__file__).with_name("lod_revisit.py"), Path(__file__).with_name("resident_lod.py"), Path(__file__).with_name("room_ray_lod.py")]
    if api=="dxr":
        files += [build/"Release/rt_dxr.exe"]
        files += [build/("pathtrace.dxil"+s) for s in ("",".checker",".checker.local")]
    else:
        files += [build/"Release/rt_nri_vk_gbuffer_probe.exe"]
        files += sorted((build/"nri-shaders").glob("nri_hybrid_direct_shadow.comp*.spv"))
        files += [build/"nri-shaders"/("nri_gbuffer."+s+".spv") for s in ("vert","frag")]
    for f in files[1:]:
        h.update(f.read_bytes())
    raw = scene.read_bytes()
    cameras = [line for line in raw.splitlines() if line.split()[:1]==[b"camera"]]
    if view is not None and len(cameras)==1:
        pose = list(map(float,cameras[0].split()[1:]))
        if len(pose)==10 and np.isfinite(pose).all():
            family = h.copy()
            family.update(b"view:"+b"\n".join(line for line in raw.splitlines() if line!=cameras[0]))
            view.update(profile=CACHE/("view-"+family.hexdigest()+".json"),pose=pose)
    h.update(raw)
    return CACHE/(h.hexdigest()+".json")


def save(profile, data):
    if profile is None:
        return
    CACHE.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=CACHE, mode="w", delete=False) as f:
        json.dump({"when":time.time(), **data}, f, allow_nan=False)
    Path(f.name).replace(profile)


def read_profile(profile):
    if profile and profile.exists():
        try:
            data = json.loads(profile.read_text())
            now = time.time()
            if (data["winner"] in MODES and 0<=now-data["when"] and
                    0<=now-data.get("swept",data["when"])<7*DAY):
                return data
        except (ValueError, KeyError, TypeError, OSError):
            pass
    return None


def cached(profile):
    data = read_profile(profile)
    if data and time.time()-data["when"]<DAY:
        return data["winner"]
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


def screen(session):
    # Keep one material-only choice even if roulette dominates the low-res ranking.
    times = {m:[] for m in MODES}
    for m in MODES+MODES[::-1]:
        times[m].append(session.probe(m))
    best = [min(group,key=lambda m:mean(times[m])) for group in (MODES[1:4],MODES[4:])]
    return times, best


def fast_tune(session):
    start = time.perf_counter()
    low, best = screen(session)
    screened = time.perf_counter()
    ref_ms,_ = session.metric("ref")
    metrics = {}
    for mode in ["default",*best]:
        ms,error = session.metric(mode)
        metrics[mode] = dict(ms=[ms],**error)
    # Reject visible differences before spending another full frame on timing.
    select(metrics)
    for mode in reversed(["default",*best]):
        if metrics[mode]["safe"]:
            metrics[mode]["ms"].append(session.measure(mode))
    candidate = select(metrics)
    data = dict(winner=candidate,metrics=metrics,low_ms=low,ref_ms=ref_ms,
                screen_seconds=screened-start)
    if candidate!="default":
        pairs = {"default":[],candidate:[]}
        for name in ("default",candidate,candidate,"default"):
            pairs[name].append(session.measure(name))
        confirm(data,pairs["default"],pairs[candidate])
    data["tune_seconds"] = time.perf_counter()-start
    return data


def deferred_tune(session):
    """Do not build a quality reference until a mode wins the timing gate."""
    start = time.perf_counter()
    low,best = screen(session)
    times = {mode:[session.measure(mode)] for mode in ["default",*best]}
    viable = [m for m in best if times[m][0]<times["default"][0]]
    if viable:
        for m in reversed(viable):
            times[m].append(session.measure(m))
        # Keep this last mean alive until the decision to extend it.
        times["default"].append(session.prefix())
    finalists = [m for m in viable if survives(times["default"],times[m])]
    data = dict(winner="default",low_ms=low,full_ms=times,ref_passes=0)
    if finalists:
        ms,base = session.extend()
        metrics = {"default":dict(ms=times["default"],**base)}
        data.update(metrics=metrics,ref_ms=ms,ref_passes=6)
        for m in sorted(finalists,key=lambda name:mean(times[name])):
            # The metric dispatch already supplies a fresh GPU timestamp.
            # Credit it as the first B of B-A-A-B, leaving three extra draws.
            first,err = session.metric(m)
            metrics[m] = dict(ms=times[m],**err)
            if select(metrics)==m:
                data["winner"]=m
                baseline = [session.measure("default") for _ in range(2)]
                confirm(data,baseline,[first,session.measure(m)])
                break
    other = "default" if data["winner"]!="default" else min(best,key=lambda m:mean(times[m]))
    data.update(opponent=other,swept=time.time(),tune_seconds=time.perf_counter()-start)
    return data


def nearby(view):
    if not view:
        return None
    anchor = read_profile(view["profile"])
    if not anchor or time.time()-anchor["when"]>=DAY:
        return None
    try:
        a,b = (np.asarray(p,dtype=float) for p in (anchor["pose"],view["pose"]))
        if a.shape!=(10,) or not np.isfinite(a).all() or a[9]!=b[9] or np.array_equal(a,b):
            return None
        u,v = a[3:6]-a[:3], b[3:6]-b[:3]
        norm = np.linalg.norm
        if norm(a[:3]-b[:3])>.05*min(norm(u),norm(v)):
            return None
        for x,y in ((u,v),(a[6:9],b[6:9])):
            if not np.dot(x,y)>np.cos(np.deg2rad(5))*norm(x)*norm(y):
                return None
        return anchor["winner"]
    except (KeyError,ValueError,TypeError):
        return None


def reuse_tune(session, hint=None):
    """Retain fallback and finalist images. A moved camera borrows only a mode."""
    start = time.perf_counter()
    low,best = screen(session) if hint is None else ({},[] if hint=="default" else [hint])
    times = {m:[session.measure(m)] for m in best}
    base = times["default"] = [session.measure("default",True)]
    viable = sorted((m for m in best if times[m][0]<base[0]),key=lambda m:times[m][0])
    data = dict(winner="default",full_ms=times,low_ms=low,ref_passes=0,hint=hint)
    if viable:
        base.append(session.prefix())
        ms,error = session.extend()
        metrics = {"default":dict(ms=base,**error)}
        data.update(metrics=metrics,ref_ms=ms,ref_passes=6)
        for m in viable:
            ms,error = session.metric(m,True)
            times[m].append(ms)
            metrics[m] = dict(ms=times[m],**error)
            if select(metrics)==m:
                data["winner"]=m
                if any(t>.90*b for t,b in zip(times[m],base)):
                    pairs = {m:[],"default":[]}
                    for mode in (m,"default","default",m):
                        pairs[mode].append(session.measure(mode))
                    confirm(data,pairs["default"],pairs[m])
                if data["winner"]!="default":
                    break
                # Exclude failed pilots from subsequent selection.
                metrics[m]["ms"] = []
    winner = data["winner"]
    if hint is None:
        data["opponent"]="default" if winner!="default" else min(best,key=lambda m:mean(times[m]))
    data.update(swept=time.time(),output_ms=base[0] if winner=="default" else times[winner][-1],
                tune_seconds=time.perf_counter()-start)
    return data


def paired_tune(session, hint=None):
    """A saved baseline doubles as the first two reference passes."""
    start = time.perf_counter()
    low = {}
    if hint is None:
        # Rank within each family. Absolute low resolution speed is not a gate.
        low = {m:session.probe(m) for m in MODES[1:]}
        best = [min(group,key=low.get) for group in (MODES[1:4],MODES[4:])]
    else:
        best = [] if hint=="default" else [hint]
    times = {m:[session.measure(m)] for m in best} if hint is None else {}
    base = times["default"] = [session.prefix(True) if best else session.measure("default",True)]
    # Reject marginal DXR pilots before paying for six more reference passes.
    limit = base[0]*(.90 if session.api=="dxr" else 1.)
    viable = (sorted((m for m in best if times[m][0]<limit),key=lambda m:times[m][0])
              if hint is None else best)
    data = dict(winner="default",full_ms=times,low_ms=low,ref_passes=0,hint=hint)
    if viable:
        ms,error = session.extend()
        metrics = {"default":dict(ms=base,**error)}
        data.update(metrics=metrics,ref_ms=ms,ref_passes=6)
        for m in viable:
            measured,error = session.metric(m,True)
            trial = times.setdefault(m,[])
            trial.append(measured)
            row = metrics[m] = dict(ms=trial,**error)
            select({"default":metrics["default"],m:row})
            if not row["safe"] or max(trial)>=base[0]:
                continue
            # A large win is provisional. Resolve small margins with reverse timing.
            if max(trial)>.90*base[0]:
                if len(trial)==1:
                    trial.append(session.measure(m))
                if len(base)==1:
                    base.append(session.measure("default"))
                if not survives(base,trial):
                    continue
            data.update(winner=m,output_ms=measured)
            break
    if hint is None:
        data["opponent"]="default" if data["winner"]!="default" else min(best,key=lambda m:mean(times[m]))
    data.setdefault("output_ms",base[0])
    data.update(swept=time.time(),tune_seconds=time.perf_counter()-start)
    return data


def drift_ratio(before, baseline, after):
    """Interpolate multiplicative load at the baseline's time midpoint."""
    (b,t0),(a,t1),(c,t2) = before,baseline,after
    if not t0<t1<t2 or max(b,c)>1.25*min(b,c):
        return None
    return b*(c/b)**((t1-t0)/(t2-t0))/a


def tile_tune(session,hint=None,*,compact=True):
    start = time.perf_counter()
    if hint=="default":
        return paired_tune(session,hint)
    low = {} if hint else {m:session.probe(m) for m in MODES[1:]}
    mode = hint or min(low,key=low.get)

    def timed(fn):
        t0 = time.perf_counter()
        ms = fn()
        return ms,(t0+time.perf_counter())*.5

    before = timed(lambda:session.measure(mode))
    base = timed(lambda:session.prefix(True))
    times = {mode:[before[0]],"default":[base[0]]}
    data = dict(winner="default",output_ms=base[0],low_ms=low,full_ms=times,
                hint=hint,ref_passes=0)
    # Bound expensive outliers before producing the second candidate.
    if before[0]<base[0]*(.95 if session.api=="dxr" else 1.05):
        t0 = time.perf_counter()
        ms,err = session.classify(mode,compact=compact)
        after = ms,(t0+time.perf_counter())*.5
        times[mode].append(ms)
        ratio = drift_ratio(before,base,after)
        data.update(ratio=ratio,display_error=err)
        if (ratio is not None and ratio<=.95 and err["mae8"]<=1 and err["tail8"]<.01):
            ref_ms,bound = session.sparse(compact=compact)
            data.update(ref_ms=ref_ms,bound=bound,ref_passes=6)
            # Leave roundoff headroom below the 1.01 full-image limit.
            if bound["lhs"]<=1.0099*bound["rhs"]:
                data.update(winner=mode,output_ms=ms)
    if not hint:
        data["opponent"]=mode if data["winner"]=="default" else "default"
    data.update(swept=time.time(),tune_seconds=time.perf_counter()-start)
    return data


def render(api, scene, target, refresh=False):
    view = {}
    profile = identity(api,scene,view)
    data = None if refresh else read_profile(profile)
    now = time.time()
    event = "hit"
    elapsed = 0.
    passive = passive_visit(data,now)
    if data and (now-data["when"]<DAY or passive):
        mode = data["winner"]
        x, ms = draw(api,None,mode,True,scene=scene,target=target)
        if passive:
            event = "deferred"
            data["audit"]["visit"]+=1
            save(profile,data)
    else:
        with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as session:
            check = revisit(session,data,now) if eligible(data,now) else None
            if check is None:
                hint = nearby(view) if not refresh and not data else None
                event = "tune" if hint is None else "camera"
                data = tile_tune(session,hint)
                if view and hint is None:
                    save(view["profile"],dict(winner=data["winner"],pose=view["pose"]))
                elapsed = data["tune_seconds"]
                mode = data["winner"]
                ms = data["output_ms"]
            else:
                event = "audit"
                mode,ms = check["mode"],check["ms"]
            shutil.copyfile(session.path(mode),target)
            x = read_pfm(target)
        save(profile,data)
    Image.fromarray(display(x)).save(target.with_suffix(".png"))
    return dict(mode=mode, cache_hit=event!="tune", event=event, ms=ms,
                tune_seconds=elapsed,extra_ref_passes=data.get("ref_passes",0) if event in ("tune","camera") else 0)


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
