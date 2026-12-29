"""Resident DXR and Vulkan trials. Keep debug-layer runs separate from GPU timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import tempfile

from studio_service import Studio

LANES = {"prefix": 1, "match": 2, "multi": 3, "counts": 4, "half": 5}
FLAGS = {"upload": "UPLOAD", "graph": "GRAPH", "sync": "SYNC", "wave": "WAVE"}
REPORT = {"upload": "gpu_upload", "graph": "graph", "sync": "enhanced", "wave": "wave_ops"}


DISPATCH = {"count":0, "zero":1, "full":2}


def trial(scene, image, mode, count, validate, queue, plain, api):
    for name in list(os.environ):
        if name.startswith("RT_STUDIO_"):
            del os.environ[name]
    if mode in DISPATCH:
        os.environ["RT_STUDIO_DISPATCH"]=mode
    enabled = [] if mode=="base" or mode in DISPATCH else mode.split("+")
    report=REPORT.copy()
    if api=="vulkan":
        report.update(ballot="ballot",sync="sync2",wide="wide",partition="partition",clas="clas",sm="sm")
    for flag in enabled:
        if api=="vulkan" and flag=="ballot":
            os.environ["RT_STUDIO_WAVE"]="ballot"
        elif api=="vulkan" and flag=="wide":
            os.environ["RT_STUDIO_SYNC"]="wide"
        elif api=="vulkan" and flag in ("partition","clas","sm"):
            os.environ["RT_STUDIO_"+flag.upper()]="1"
        elif flag in LANES:
            os.environ["RT_STUDIO_LANES"]=flag
        else:
            os.environ["RT_STUDIO_"+FLAGS[flag]]="1"
    if validate:
        os.environ["RT_STUDIO_VALIDATE"]="1"
    elif not plain:
        os.environ.update(RT_STUDIO_TIMING="1", RT_STUDIO_STAGES="1")
    with Studio(api, scene, image, 12, queue) as studio:
        ready=studio.ready
        if mode in DISPATCH and ready.get("dispatch_mode")!=DISPATCH[mode]:
            raise ValueError(("fallback", mode, ready))
        if not all(ready["lanes"]==LANES[name] if name in LANES else ready[report[name]] for name in enabled):
            raise ValueError(("fallback", mode, ready))
        saved=studio.render()
        digest=hashlib.sha256(image.read_bytes()).hexdigest()
        rows=[studio.trace() for _ in range(count)]
    result=dict(api=api, mode=mode, queue=queue, ready=ready, sha256=digest, validate=validate)
    if "counts" in enabled:
        import sys
        sys.path.insert(0, "tools")
        from pfm import read_pfm
        counts=read_pfm(image)
        result["reservations"], result["waves"]=counts[:,:,:2].sum(axis=(0,1))
        result["material_visits"]=(counts[:,:,2]%256).sum()
        result["leaders"]=(counts[:,:,2]//256).sum()
        assert 0<result["leaders"]<=result["material_visits"]
        assert 0<result["waves"]<=result["reservations"]
    if validate:
        for field in ["warnings", "errors"]:
            result[field]=sum(row[field] for row in [ready, saved, *rows])
    else:
        stages=["gpu_ms"] if plain else ["gpu_ms","intersect_ms","material_ms","shadow_ms"]
        for field in stages+["total_ms"]:
            values=[row[field] for row in rows]
            if not all(v>0 for v in values):
                raise ValueError((field, values))
            result[field]=median(values)
        result["samples"]=[[row[k] for k in stages] for row in rows]
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("scene", type=Path)
    parser.add_argument("--modes", nargs="+", default=["base","graph","sync","wave","graph+sync"])
    parser.add_argument("--count", type=int, default=7)
    parser.add_argument("--validate", action="store_true")
    parser.add_argument("--plain",action="store_true",help="only frame timestamps")
    parser.add_argument("--queue", choices=["wave","global","stream"],default="wave")
    parser.add_argument("--api",choices=["dxr","vulkan"],default="dxr")
    args=parser.parse_args()
    if args.api=="vulkan":
        if args.validate or args.queue!="wave":
            parser.error("Vulkan trials use the local queue and external validation layers")
        args.plain=True
        if any(set(m.split("+"))-{"wave","sync","wide","base","partition","clas","sm","ballot"} for m in args.modes):
            parser.error("use --modes base partition wide sync wave clas sm ballot for Vulkan")
    with tempfile.TemporaryDirectory() as tmp:
        import sys
        sys.path.insert(0, "tools")
        from pfm import read_pfm
        ref=None
        for mode in args.modes:
            row=trial(args.scene,Path(tmp)/"frame.pfm", mode, args.count, args.validate, args.queue, args.plain, args.api)
            if ref is None:
                baseline=read_pfm(Path(tmp)/"frame.pfm")
            elif mode!="counts":
                err=abs(read_pfm(Path(tmp)/"frame.pfm")-baseline)
                row["max_delta"]=float(err.max())
                row["rmse_delta"]=float((err**2).mean()**.5)
                row["changed_pixels"]=int((err.max(axis=2)>0).sum())
            ref=ref or row["sha256"]
            row["matches_first"]=ref==row["sha256"]
            print(json.dumps(row, allow_nan=False),flush=True)
