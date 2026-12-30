"""Select a Wavefront queue by measured GPU time and retain the winning image."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import re
import subprocess
import time
from pathlib import Path
from statistics import median

import numpy as np
from PIL import Image
from auto_lod import display, out, read_pfm

MODES = ("wave","global","stream")


def schedule(max_wait, sample=None, clock=time.monotonic, sleep=time.sleep, *, limit=80, consecutive=1):
    """Bounded studio job admission. Unsupported/multi-GPU hosts fail open."""
    def load():
        rows=subprocess.check_output(["nvidia-smi","--query-gpu=utilization.gpu",
            "--format=csv,noheader,nounits"],text=True,timeout=2).strip().splitlines()
        return int(rows[0]) if len(rows)==1 else None
    start=clock()
    quiet=0
    delay=.15
    while True:
        try:
            busy=(sample or load)()
        except (OSError,ValueError,subprocess.SubprocessError):
            busy=None
        remaining=max_wait-(clock()-start)
        quiet=quiet+1 if busy is not None and busy<limit else 0
        if busy is None or quiet>=consecutive or remaining<=0:
            return clock()-start,busy
        sleep(min(remaining,delay))
        delay=min(1.,delay*1.6)


@contextmanager
def admission(path,timeout=90.):
    """Serialize cooperating benchmark jobs across APIs. Closing releases on crash."""
    if not path:
        yield
        return
    start=time.monotonic()
    with Path(path).open("a+b") as lock:
        lock.seek(0)
        while True:
            try:
                if os.name=="nt":
                    import msvcrt
                    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except (BlockingIOError,PermissionError):
                if time.monotonic()-start>=timeout:
                    raise TimeoutError("studio GPU admission timed out")
                time.sleep(.05)
        print(f"studio_admission_s={time.monotonic()-start:.4f}",flush=True)
        yield


def studio_command(api,scene,pfm,mode,spp):
    build = Path("build-hybrid-preview-"+api)
    if api=="dxr":
        cmd = [build/"Release/rt_dxr.exe",scene,pfm,str(spp),"42","4","--compact-mesh","--no-stats","--local-scene"]
    else:
        s = build/"nri-shaders"
        cmd = [build/"Release/rt_nri_vk_gbuffer_probe.exe",scene,s/"nri_gbuffer.vert.spv",
               s/"nri_gbuffer.frag.spv","--position-mode","ray-plane","--direct-shadow",
               s/"nri_hybrid_direct_shadow.comp.spv",pfm,"--local-scene","--no-visibility","--allow-ambiguous-edges",
               "--indirect-bounces","3","--indirect-samples",str(spp),"--area-samples","1"]
    return cmd+["--pipeline-setup","--path-"+mode,"--path-adaptive","--path-studio"]


def draw(api,scene,pfm,mode,spp):
    cmd=studio_command(api,scene,pfm,mode,spp)
    with admission(os.getenv("RT_STUDIO_GATE")):
        child=os.environ.copy()
        if "RT_STUDIO_SLICE" in child or "RT_STUDIO_FINAL_ONLY" in child:
            print("studio_resolve="+str(("RT_STUDIO_FINAL_ONLY" in child,child.get("RT_STUDIO_SLICE"))),flush=True)
        if os.environ.get("RT_STUDIO_SCHEDULE"):
            waited,busy=schedule(8.,limit=35,consecutive=3) if os.environ.get("RT_STUDIO_QUIET") else schedule(8.)
            if child.get("RT_STUDIO_FLOW") not in (None,"auto") and busy is not None and busy>=35:
                child["RT_STUDIO_FLOW"]="busy"
            elif child.get("RT_STUDIO_FLOW")=="pressure":
                del child["RT_STUDIO_FLOW"]
            print(f"studio_schedule_s={waited:.4f} gpu_percent={busy}",flush=True)
        proc = subprocess.run(cmd,capture_output=True,text=True,env=child)
    for line in proc.stderr.splitlines():
        if line.startswith(("studio_pressure_percent=","studio_slice_wait_ms=","studio_flow_ms=","studio_bounces_ms=","studio_local=","studio_variants=","studio_graph","studio_wave=","studio_enhanced=","studio_frames_ms=","studio_stages_ms=","studio_batch_ms=","studio_stream=","studio_aabbs=","studio_budget=","studio_samples_ms=","studio_wait_ms=","studio_scene_cache=","studio_mesh_cache=","studio_blas_cache=")):
            print(line,flush=True)
    if proc.returncode:
        raise RuntimeError((proc.returncode,proc.stderr[-500:],proc.stdout[-250:]))
    if api=="dxr":
        ms=json.loads(pfm.with_suffix(".pfm.json").read_text())["gpu_dispatch_ms"]
    else:
        timing=re.search(r"\bworkload_ms=\s*([^\s]+)",proc.stdout)
        if timing is None:
            raise RuntimeError(f"missing Vulkan timestamp: {proc.stdout[-500:]}")
        ms=float(timing[1])
    x=read_pfm(pfm)
    if not np.isfinite(x).all() or x.max()<=0 or not 0<ms<1e7:
        raise RuntimeError("invalid studio render")
    Image.fromarray(display(x)).save(pfm.with_suffix(".png"))
    print(api,mode,ms,flush=True)
    return ms,x



def choose(times):
    # Require wins on both sides of the crossover. Do not switch on a tie.
    if any(len(times[m]) != 2 for m in MODES):
        return 'wave'
    eligible = [m for m in MODES[1:] if all(
        0<t<.97*w for t,w in zip(times[m],times["wave"],strict=True))]
    return min(eligible,key=lambda m:median(times[m]),default="wave")


def profile(api,scene,spp,env=None):
    env=os.environ if env is None else env
    device=subprocess.check_output(
        ["nvidia-smi","--query-gpu=uuid,driver_version","--format=csv,noheader"],
        text=True,timeout=5).strip().splitlines()
    if len(device)!=1:
        return None
    build=Path("build-hybrid-preview-"+api)
    files=[Path(__file__),scene,scene.with_suffix(".wfl")]
    if api=="dxr":
        files += [build/"Release/rt_dxr.exe",*sorted(build.glob("pathtrace.dxil.wave*.[012]"))]
        if any("RT_STUDIO_"+k in env for k in ("FIBER","LINKS","BOUNCE")):
            files += sorted(build.glob("pathtrace.dxil.wave*.[htb][0123]"))
        if "RT_STUDIO_GRAPH" in env:
            files += sorted(build.glob("pathtrace.dxil.wave*.graph"))
    else:
        files += [build/"Release/rt_nri_vk_gbuffer_probe.exe",
                  build/"nri-shaders/nri_hybrid_direct_shadow.comp.spv.wave"]
        for key, variant in (("WAVE","subgroup"),("PARTITION","partition")):
            if "RT_STUDIO_"+key in env:
                files.append(build/("nri-shaders/nri_hybrid_direct_shadow.comp.spv.wave."+variant))
    # The studio exporter writes material declarations before its triangle list.
    with scene.open("rb") as src:
        for line in src:
            if line.startswith((b"albedo-map ",b"obj ")):
                files.append(scene.parent/line.decode().split()[2])
    linear="RT_STUDIO_LINEAR" in env
    single="RT_STUDIO_SINGLE" in env
    geometry=tuple("RT_STUDIO_"+key in env for key in
                   ("FLOW","LOOKAHEAD","FINAL_ONLY","NATIVE","TUBES","PADDED","TIGHT","LUT","PACE","DSTORAGE","STREAM","WAVE","PARTITION","SYNC","GRAPH","BVNDF","FIBER","LINKS","BOUNCE"))
    study=env.get("RT_STUDIO_BOUNCE")
    h=hashlib.sha256(f"{env.get('RT_STUDIO_SLICE')}/{env.get('RT_STUDIO_FLOW')}/{study}/{geometry}/{single}/{linear}/{api}/{device[0]}/{spp}".encode())
    for path in files:
        h.update(str(path.resolve()).encode())
        h.update(str(path.stat().st_size).encode())
        with path.open("rb") as src:
            for block in iter(lambda:src.read(2**20),b""):
                h.update(block)
    return out/("studio-"+h.hexdigest()+".json")


def render(api,scene,target,spp=8,refresh=False):
    import tempfile
    import shutil
    started=time.perf_counter()
    out.mkdir(exist_ok=True,parents=True)
    target.parent.mkdir(exist_ok=True,parents=True)
    if "RT_STUDIO_LOCAL" in os.environ or "RT_STUDIO_JUNKSHOP" in os.environ:
        # The local queue layout excludes the global and stream candidates.
        ms,_=draw(api,scene,target,"wave",spp)
        return dict(hit=False,winner="wave",ms=ms,seconds=time.perf_counter()-started)
    try:
        cache=profile(api,scene,spp)
    except (OSError,subprocess.SubprocessError):
        cache=None
    if cache and cache.exists() and not refresh and 0<=time.time()-cache.stat().st_mtime<86400:
        try:
            mode=json.loads(cache.read_text())["winner"]
        except (KeyError,TypeError,ValueError):
            mode=None
        if mode in MODES:
            ms,_=draw(api,scene,target,mode,spp)
            return dict(hit=True,winner=mode,ms=ms,seconds=time.perf_counter()-started)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        times={m:[] for m in MODES}
        for mode in MODES+MODES[::-1]:
            ms,image=draw(api,scene,Path(temp)/(mode+".pfm"),mode,spp)
            times[mode].append(ms)
            if mode=="wave":
                base=image
                base_display=display(base).astype(np.int16)
            elif np.mean((image-base)**2)>1e-10 or abs(display(image).astype(np.int16)-base_display).max()>1:
                times[mode][-1]=0
        winner=choose(times)
        for suffix in (".pfm",".png"):
            shutil.copyfile(Path(temp)/(winner+suffix),target.with_suffix(suffix))
    result=dict(hit=False,winner=winner,times=times,seconds=time.perf_counter()-started)
    if cache:
        with tempfile.NamedTemporaryFile(dir=out,mode="w",delete=False) as f:
            json.dump(result,f)
        Path(f.name).replace(cache)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api",choices=("dxr","vulkan"))
    parser.add_argument("scene",type=Path)
    parser.add_argument("target",type=Path)
    parser.add_argument("--spp",type=int,default=8)
    parser.add_argument("--refresh",action="store_true")
    parser.add_argument("--studio-cache",type=Path,help="trusted local directory for mesh and serialized BLAS")
    args=parser.parse_args()
    directory=vars(args).pop("studio_cache")
    if directory:
        os.environ["RT_STUDIO_CACHE"]=str(directory.resolve())
    if args.spp <= 0:
        parser.error("positive spp required")
    if args.target.suffix!=".pfm":
        parser.error("target must end in .pfm")
    print(json.dumps(render(**vars(args))))
