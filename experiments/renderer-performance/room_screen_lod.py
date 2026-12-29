"""Full HD audit of low-res screening. Old/new tuning share one warmed GPU scene."""
import json
from pathlib import Path
from statistics import median
import tempfile
import time

import numpy as np
from PIL import Image

from auto_lod import MODES, Session, display, fast_tune, tune, identity, save
from room_ray_lod import out, root, read_pfm


def run(api,room):
    key = api+"-"+room
    scene = root/room/(room+".rt")
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as s:
        # Isolate driver setup. Compare selection on the same pipeline and inputs.
        s.measure("default")
        warm = time.perf_counter()-start
        old, new = [], []
        for method in (fast_tune,tune,tune,fast_tune):
            data = method(s)
            (old if method is tune else new).append(data)
            print(key,method.__name__,data["winner"],data["tune_seconds"],flush=True)
        chosen = new[-1]["winner"]
        times = {"auto":[],"default":[],"combo":[]}
        for _ in range(3):
            for m in ("default","auto","combo","combo","auto","default"):
                times[m].append(s.measure(chosen if m=="auto" else m))
        expected = read_pfm(s.path(chosen))
        s.measure(chosen,True)
        assert np.array_equal(expected,read_pfm(s.path(chosen)))
        # Verify all six modes, including the candidates eliminated in the preview.
        ref = read_pfm(s.path("ref"))
        base = display(read_pfm(s.path("default"))).astype(np.int16)
        s.metric("ref")
        audit = {}
        for m in MODES:
            _, gpu = s.metric(m)
            x = read_pfm(s.path(m))
            diff = abs(display(x)-base)
            cpu = dict(mse=float(np.mean((x-ref)**2)),mae8=float(diff.mean()),
                       tail8=float(np.mean(diff>8)))
            audit[m] = dict(cpu=cpu,gpu=gpu)
            for f,tol in (("mse",1e-5),("mae8",1e-4),("tail8",1e-5)):
                if abs(cpu[f]-gpu[f])>tol:
                    raise ValueError((key,m,f,cpu,gpu))
            assert (cpu["tail8"]<.01)==(gpu["tail8"]<.01)
        sheet = Image.new("RGB",(5760,1080))
        for i,m in enumerate(("default",old[-1]["winner"],chosen)):
            view = Image.fromarray(display(read_pfm(s.path(m))))
            sheet.paste(view,(1920*i,0))
            if i==2:
                view.save(out/f"{key}-screen.png")
        sheet.save(out/f"{key}-screen-three.png")
        sheet.thumbnail((960,180))
        sheet.save(out/f"{key}-screen-thumb.png")
        print(key,chosen,{m:median(t) for m,t in times.items()},flush=True)
        save(identity(api,scene),new[-1])
        return dict(warmup_seconds=warm,old=old,new=new,holdout_ms=times,audit=audit)


if __name__=="__main__":
    report = {}
    for api in ("dxr","vulkan"):
        for room in ("kitchen","bathroom"):
            report[api+"-"+room] = run(api,room)
            Path("docs/measurements/screen-lod.json").write_text(
                json.dumps(report,indent=2,allow_nan=False)+"\n",newline="\n")
