"""Audit resident Studio filters against independent raw renders and CUDA OIDN."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile

import numpy as np
from studio_service import Studio
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm


def quality(rgb, target):
    if not np.isfinite(rgb).all() or rgb.shape != target.shape:
        raise ValueError("invalid frame")
    h,w = target.shape[:2]
    result = {}
    for key, rect in dict(full=(0,0,1,1),hair=(.62,.35,.66,.47),
                          foreground=(.74,.75,.95,.98),dark=(.01,.59,.24,.98)).items():
        l,t,r,b = rect
        region = np.s_[int(h*t):int(h*b),int(w*l):int(w*r)]
        x,y = rgb[region],target[region]
        result[key+"_rmse"] = float(np.sqrt(np.mean((x-y)**2)))
        if key not in ("hair","foreground"):
            continue
        # Use the same mask on every candidate. Measure both edge loss and added noise.
        dx,dy = (np.diff(np.log1p(10*np.maximum(im,0)).mean(axis=2),axis=1) for im in (x,y))
        edge = np.abs(dy)>=np.quantile(np.abs(dy),.9)
        result[key+"_edge_rmse"] = float(np.sqrt(np.mean((dx[edge]-dy[edge])**2)))
        result[key+"_contrast"] = float(np.mean(np.abs(dx[edge]))/max(1e-10,np.mean(np.abs(dy[edge]))))
    return result


def render(args, api, mode, file, seed=42, spp=12, count=5):
    with tempfile.TemporaryFile() as log:
        try:
            with Studio(api,args.scene,file,spp=spp,seed=seed,denoise=mode,log=log) as worker:
                saved = worker.render()
                digest = hashlib.sha256(file.read_bytes()).hexdigest()
                gpu = [worker.trace()["gpu_ms"] for _ in range(count)]
                transfer = [worker.render()["total_ms"] for _ in range(min(3,count))]
                if hashlib.sha256(file.read_bytes()).hexdigest()!=digest:
                    raise ValueError("image changed after replay")
                row = dict(api=api,mode=mode,seed=seed,spp=spp,sha256=digest,
                           setup_ms=worker.ready["startup_ms"],gpu_ms=gpu,save_ms=transfer,
                           state_bytes=int(worker.ready["state_bytes"]),first_ms=saved["total_ms"])
        finally:
            log.seek(0)
            text=log.read().decode(errors="replace")
            if "studio_variants=" not in text:
                print(text[-900:],file=sys.stderr)
        if mode=="raw" and "studio_local=raw" not in text:
            raise ValueError("raw shader not selected")
    return read_pfm(file),row


def compare(args, folder):
    file=folder/"render.pfm"
    ref=None
    for seed in (914,75013,409718):
        frame,row=render(args,"dxr","raw",file,seed,48,1)
        ref=frame/3 if ref is None else ref+frame/3
        print(json.dumps(row),flush=True)
    for api in ("dxr","vulkan"):
        for mode in ("raw","default","split","neural","combined"):
            frame,row=render(args,api,mode,file)
            row.update(quality(frame,ref))
            print(json.dumps(row,allow_nan=False),flush=True)
            if mode!="raw":
                continue
            source,output=folder/"input.raw",folder/"output.raw"
            frame.astype("f").tofile(source)
            h,w=frame.shape[:2]
            stats=json.loads(subprocess.check_output([args.oidn,source,output,str(w),str(h),"cuda","7"]))
            denoised=np.fromfile(output,dtype="f").reshape(frame.shape)
            print(json.dumps(dict(api=api,mode="oidn",oidn=stats,
                                  save_plus_filter_ms=median(row["save_ms"])+median(stats["resident_ms"]),
                                  **quality(denoised,ref)),allow_nan=False),flush=True)
            source.unlink()
            output.unlink()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("scene",type=Path)
    parser.add_argument("oidn",type=Path)
    for key in list(os.environ):
        if key.startswith("RT_STUDIO_"):
            del os.environ[key]
    with tempfile.TemporaryDirectory() as d:
        compare(parser.parse_args(),Path(d))
