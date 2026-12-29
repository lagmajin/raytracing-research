"""Measure the production selector including rejection before queue consumption."""
import json
import tempfile
from statistics import median

import numpy as np
from PIL import Image

from auto_lod import Session, display, tile_tune
from transport_sweep import root, out, read_pfm


def run(api,room):
    scene = root/room/(room+".rt")
    rows = []
    images = {}
    with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as s:
        s.measure("default")
        s.measure("ref",True)
        ref = read_pfm(s.path("ref"))
        for compact in (False,True,True,False):
            data = tile_tune(s,compact=compact)
            base = read_pfm(s.path("default"))
            x = read_pfm(s.path(data["winner"]))
            mse = float(np.mean((x-ref)**2))
            assert mse<=1.01*np.mean((base-ref)**2)
            images[compact] = x
            rows.append(dict(queue=compact,mode=data["winner"],seconds=data["tune_seconds"],
                             extra=data["ref_passes"],mse=mse))
            print(api,room,rows[-1],flush=True)
    sheet = Image.fromarray(np.concatenate([display(i) for i in (base,images[False],images[True])],axis=1))
    tag = "queue-auto-"+api+"-"+room
    sheet.save(out/(tag+".png"))
    sheet.resize((1080,203),Image.Resampling.LANCZOS).save(out/(tag+"-thumb.png"))
    return dict(rows=rows,seconds=[median(r["seconds"] for r in rows if r["queue"]==q)
                                   for q in (False,True)])


if __name__=="__main__":
    results = {}
    for backend in ("dxr","vulkan"):
        for name in ("kitchen","bathroom"):
            results[backend+"-"+name] = run(backend,name)
            (out/"queue-auto.json").write_text(json.dumps(results,indent=2)+"\n")
