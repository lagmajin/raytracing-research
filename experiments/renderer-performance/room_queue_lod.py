"""A/B identical FHD reference work. Run from repo root."""
import json
import tempfile
import time
from statistics import median

import numpy as np
from PIL import Image
from auto_lod import Session, display
from transport_sweep import root, out, read_pfm


def compare(api,room):
    scene = root/room/(room+".rt")
    key = api+"-"+room
    rows = []
    images = {}
    with tempfile.TemporaryDirectory(dir=out) as tmp, Session(api,scene,tmp) as s:
        s.measure("default")
        s.measure("ref",True)
        ref = read_pfm(s.path("ref"))
        for compact in [False,True,True,False]*2:
            start = time.perf_counter()
            s.prefix(True)
            t = time.perf_counter()
            _,err = s.classify("both",compact)
            stamp = time.perf_counter()
            ms,bound = s.sparse(compact)
            end = time.perf_counter()
            rows.append(dict(queue=compact,ms=ms,wall_ms=(end-start)*1000,
                             classify_ms=(stamp-t)*1000,extend_ms=(end-stamp)*1000))
            print(key,compact,round(ms,2),round(rows[-1]["wall_ms"],2),bound,flush=True)
            base = read_pfm(s.path("default"))
            x = read_pfm(s.path("both"))
            if len(rows)==1:
                reference = bound,err
            assert (bound,err)==reference,(bound,err,reference)
            assert x.shape==(1080,1920,3)
            images[compact] = x
        assert np.array_equal(images[False],images[True])
        delta = (x-base)**2
        mask = delta.reshape(135,8,240,8,3).sum((1,3,4))>.005
        active = mask.repeat(8,0).repeat(8,1)[:,:,None]
        lhs = np.where(active,(x-ref)**2,101*delta).mean()
        rhs = np.where(active,(base-ref)**2,0).mean()
        assert abs(mask.sum()-bound["tiles"])<=1 and np.allclose(
            [lhs,rhs],[bound["lhs"],bound["rhs"]],rtol=.001,atol=1e-7),bound
        safe = bound["lhs"]<=1.0099*bound["rhs"] and err["mae8"]<=1 and err["tail8"]<.01
        chosen = x if safe else base
        assert np.mean((chosen-ref)**2)<=1.01*np.mean((base-ref)**2)
    sheet = Image.fromarray(np.concatenate([display(i) for i in (base,images[False],images[True])],axis=1))
    tag = "queue-"+key
    sheet.save(out/(tag+".png"))
    sheet.resize((1080,203),Image.Resampling.LANCZOS).save(out/(tag+"-thumb.png"))
    Image.fromarray(display(chosen)).save(out/(tag+"-checked.png"))
    stats = {field:[median(r[field] for r in rows if r["queue"]==q) for q in (False,True)]
             for field in ("ms","wall_ms","classify_ms","extend_ms")}
    return dict(rows=rows,stats=stats,bound=bound,err=err,safe=safe,
                mse=[float(np.mean((i-ref)**2)) for i in (base,x,chosen)])


if __name__=="__main__":
    results = {}
    for backend in ("dxr","vulkan"):
        for name in ("kitchen","bathroom"):
            results[backend+"-"+name] = compare(backend,name)
            (out/"queue-lod.json").write_text(json.dumps(results,indent=2)+"\n")
