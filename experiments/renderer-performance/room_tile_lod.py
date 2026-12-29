"""Resident FHD selection including PFM output. Run from repo root."""
import json
import tempfile
import time
from pathlib import Path
from statistics import median
import numpy as np
from PIL import Image
import auto_lod as a
from transport_sweep import root, out, read_pfm


def compare(api, scene, key, moved):
    view = {}
    a.identity(api,scene,view)
    hint = a.nearby(view) if moved else None
    assert not moved or hint is not None
    rows = []
    with tempfile.TemporaryDirectory(dir=out) as tmp, a.Session(api,scene,tmp) as s:
        s.measure("default")
        for old in (True,False,False,True):
            start = time.perf_counter()
            if old:
                d = a.paired_tune(s,hint)
            else:
                d = a.tile_tune(s,hint,compact=False)
            elapsed = (time.perf_counter()-start)*1000
            w = d["winner"]
            rows.append(dict(old=old,wall_ms=elapsed,mode=w,extra=d["ref_passes"],full=d["full_ms"],ratio=d.get("ratio"),bound=d.get("bound")))
            print(key,moved,old,w,round(elapsed,2),flush=True)
            x = read_pfm(s.path(w))
            if old:
                previous = x
            else:
                chosen = x
                mode = w
                if not moved:
                    a.save(view["profile"],dict(winner=w,pose=view["pose"]))
        s.measure("default",True)
        base = read_pfm(s.path("default"))
        s.measure("ref",True)
        ref = read_pfm(s.path("ref"))
        s.measure(mode,True)
        assert np.array_equal(chosen,read_pfm(s.path(mode)))
        assert np.mean((chosen-ref)**2)<=1.01*np.mean((base-ref)**2)
        s.prefix(True)
        s.classify("both")
        sparse_ms,bound = s.sparse()
        candidate = read_pfm(s.path("both"))
        delta = (candidate-base)**2
        mask = delta.reshape(135,8,240,8,3).sum((1,3,4))>.005
        active = mask.repeat(8,0).repeat(8,1)[:,:,None]
        lhs = np.where(active,(candidate-ref)**2,101*delta).mean()
        rhs = np.where(active,(base-ref)**2,0).mean()
        assert abs(mask.sum()-bound["tiles"])<=1 and np.allclose(
            [lhs,rhs],[bound["lhs"],bound["rhs"]],rtol=.001,atol=1e-7),bound
        s.prefix()
        dense_ms,_ = s.extend()
        _,err = s.metric(a.MODES[1],True)
        probe = read_pfm(s.path(a.MODES[1]))
        assert np.isclose(err["mse"],np.mean((probe-ref)**2),rtol=.002,atol=1e-8),err
        times = {m:median(s.measure(m) for _ in range(5)) for m in sorted({"default",mode})}
    images = [base,previous,chosen]
    assert chosen.shape==(1080,1920,3)
    sheet = Image.fromarray(np.concatenate([a.display(i) for i in images],axis=1))
    tag = "tile-"+key+("-move" if moved else "-still")
    sheet.save(out/(tag+".png"))
    sheet.resize((1080,203),Image.Resampling.LANCZOS).save(out/(tag+"-thumb.png"))
    return dict(check=dict(sparse=sparse_ms,dense=dense_ms,**bound),rows=rows,hint=hint,gpu_ms=times,mse=[float(np.mean((i-ref)**2)) for i in images],
                mae8=float(abs(a.display(base).astype(int)-a.display(chosen)).mean()))


def main(apis=("vulkan","dxr"),filename="tile-lod.json"):
    report = {}
    with tempfile.TemporaryDirectory(dir=out) as cache:
        a.CACHE = Path(cache)
        for api in apis:
            for room in ("bathroom","kitchen"):
                key = api+"-"+room
                scene = root/room/(room+".rt")
                report[key] = compare(api,scene,key,False)
                lines = scene.read_text().splitlines()
                for i,line in enumerate(lines):
                    if line.startswith("camera "):
                        w = line.split()
                        for j,delta in ((1,.015),(4,.025)):
                            w[j] = str(float(w[j])+delta)
                        lines[i] = " ".join(w)
                with tempfile.NamedTemporaryFile(mode="w",dir=scene.parent,suffix=".rt",delete=False) as f:
                    f.write("\n".join(lines)+"\n")
                moved = Path(f.name)
                try:
                    report[key+"-move"] = compare(api,moved,key,True)
                finally:
                    moved.unlink()
                (out/filename).write_text(json.dumps(report,indent=2)+"\n")


if __name__=="__main__":
    main()
