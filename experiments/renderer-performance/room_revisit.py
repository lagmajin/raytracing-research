"""Run from repository root. Revisit time is simulated, GPU work is real."""
import json
from pathlib import Path
from statistics import median
import tempfile
import time

import numpy as np
from PIL import Image

from auto_lod import Session, deferred_tune, fast_tune, display
from room_ray_lod import out, root, read_pfm
from lod_revisit import DAY, revisit


def run(api,room):
    scene = root/room/(room+".rt")
    key = api+"-"+room
    with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as s:
        s.measure("default")
        old,new = [],[]
        for fn in (deferred_tune,fast_tune,fast_tune,deferred_tune):
            data = fn(s)
            (new if fn is deferred_tune else old).append(data)
            print(key,fn.__name__,data["winner"],data["tune_seconds"],flush=True)
        chosen = new[-1]["winner"]
        trial = dict(new[-1],when=new[-1]["swept"])
        visits = []
        for i in range(4):
            started = time.perf_counter()
            audit = revisit(s,trial,trial["swept"]+DAY+1+i)
            wall = time.perf_counter()-started
            visits.append(dict(audit=audit,seconds=wall))
            if audit is None:
                trial = deferred_tune(s)
                s.measure(trial["winner"],True)
                visits[-1]["seconds"] = time.perf_counter()-started
                break
        # Independent full reference and exact prefix check, outside tuning.
        s.metric("ref")
        _,base = s.metric("default")
        _,candidate = s.metric("combo")
        prefix = s.prefix()
        tail,extended = s.extend()
        _,test = s.metric("combo")
        assert base==extended and candidate==test
        times = {"default":[],"auto":[],"combo":[]}
        for _ in range(3):
            for m in ("default","auto","combo","combo","auto","default"):
                times[m].append(s.measure(chosen if m=="auto" else m))
        sheet = Image.new("RGB",(5760,1080))
        s.measure("ref",True)
        ref = read_pfm(s.path("ref"))
        mse = []
        for i,m in enumerate(("default",old[-1]["winner"],chosen)):
            s.measure(m,True)
            x = read_pfm(s.path(m))
            if not i:
                default = x
            if i==1:
                previous = x
            mse.append(float(np.mean((x-ref)**2)))
            view = Image.fromarray(display(x))
            sheet.paste(view,(1920*i,0))
            if i==2:
                view.save(out/f"{key}-revisit.png")
        sheet.save(out/f"{key}-revisit-three.png")
        sheet.thumbnail((960,180))
        sheet.save(out/f"{key}-revisit-thumb.png")
        print(key,chosen,mse,{m:median(t) for m,t in times.items()},flush=True)
        return dict(old=old,new=new,visits=visits,after_audit=trial["winner"],
                    audit_reset=visits[-1]["audit"] is None,holdout_ms=times,mse=mse,
                    matches_previous=bool(np.array_equal(previous,x)),
                    display_mae=float(abs(display(default).astype(float)-display(x)).mean()),
                    prefix_ms=prefix,tail_ms=tail,metric_match=base==extended and candidate==test)


if __name__=="__main__":
    report = {}
    for api in ("dxr","vulkan"):
        for room in ("kitchen","bathroom"):
            report[api+"-"+room] = run(api,room)
            Path("docs/measurements/revisit.json").write_text(
                json.dumps(report,indent=2,allow_nan=False)+"\n",newline="\n")
