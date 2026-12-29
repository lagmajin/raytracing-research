"""Compare the same six-mode sweep to auto-lod.json, then replay in balanced order."""
import json
from pathlib import Path
from statistics import median
import tempfile
import time

import numpy as np
from PIL import Image

from auto_lod import display, identity, save, tune
from resident_lod import Session, MODES
from room_ray_lod import out, root, read_pfm


def spread(metrics):
    # Relative difference of the two observations of each setting.
    return median(200*abs(a-b)/(a+b) for a,b in (metrics[m]["ms"] for m in MODES))


def run(api,room,old):
    key = api+"-"+room
    scene = root/room/(room+".rt")
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as session:
        data = tune(session)
        data["startup_and_tune_seconds"] = time.perf_counter()-start
        chosen = data["winner"]
        data["old_sweep_seconds"] = old["calibration_seconds_without_reference"]
        data["old_spread_pct"] = spread(old["metrics"])
        data["spread_pct"] = spread(data["metrics"])
        # A standalone comparison is available after room_auto_lod.py.
        for m in MODES+("ref",):
            a = read_pfm(session.path(m))
            b = read_pfm(out/f"lod-{key}-{m}.pfm")
            if not np.array_equal(a,b):
                raise ValueError((key,m,float(np.mean(abs(a-b)))))
        data["standalone_matches"] = 7
        durations = data["holdout_ms"] = {"default":[],"combo":[],"auto":[]}
        for _ in range(3):
            for m in ("default","combo","auto","auto","combo","default"):
                durations[m].append(session.measure(chosen if m=="auto" else m))
        # Verify switching and accumulation reset after timer-only runs.
        expected = read_pfm(session.path(chosen))
        session.measure(chosen,True)
        assert np.array_equal(expected,read_pfm(session.path(chosen)))
        sheet = Image.new("RGB",(5760,1080))
        for i,m in enumerate(("default","combo",chosen)):
            view = Image.fromarray(display(read_pfm(session.path(m))))
            sheet.paste(view,(1920*i,0))
            if i==2:
                view.save(out/f"{key}-resident.png")
        sheet.save(out/f"{key}-resident-three.png")
        sheet.thumbnail((960,180))
        sheet.save(out/f"{key}-resident-thumb.png")
        print(key,chosen,data["startup_and_tune_seconds"],data["spread_pct"],
              {m:median(t) for m,t in durations.items()},flush=True)
        save(identity(api,scene),data)
        return data


if __name__=="__main__":
    directory = Path("docs/measurements")
    prior = json.loads((directory/"auto-lod.json").read_text())
    results = {}
    for api in ("dxr","vulkan"):
        for room in ("kitchen","bathroom"):
            key = api+"-"+room
            results[key] = run(api,room,prior[key])
            (directory/"resident-lod.json").write_text(
                json.dumps(results,indent=2,allow_nan=False)+"\n",newline="\n")
