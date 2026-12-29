"""Benchmark resident native Studio modes at a fixed camera. Run from repository root."""
import argparse
import json
import os
from pathlib import Path
import statistics
import sys

import numpy as np

from studio_service import Studio
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm


def measure(api,scene,folder,repeats,normal=False):
    def path(mode):
        return folder/f"{mode}-{api}.pfm"

    modes=("base","nas","ntc","both","ntc13","ref")
    if normal:
        modes=("flat","base","nas","ntc","quality","combined","ref")
    for mode in modes:
        os.environ.pop("RT_STUDIO_NORMAL",None)
        if normal and mode!="flat":
            os.environ["RT_STUDIO_NORMAL"]="1"
        for key in ("NAS","NTC"):
            name="RT_STUDIO_"+key
            os.environ.pop(name,None)
            if mode.startswith(key.lower()) or mode=="both":
                os.environ[name]="1"
        if mode in ("quality","combined"):
            os.environ["RT_STUDIO_NTC"]="quality"
        if mode=="combined":
            os.environ["RT_STUDIO_NAS"]="1"
        with Studio(api,scene,path(mode),48 if mode=="ref" else 13 if mode=="ntc13" else 12) as renderer:
            rows=[renderer.render() for _ in range(1 if normal or mode=="ref" else repeats)]
            trace=[] if mode=="ref" else [renderer.trace() for _ in range(repeats)]
            print(json.dumps(dict(api=api,mode=mode,
                                  median_ms=statistics.median(r["gpu_ms"] for r in trace or rows),
                                  ready=renderer.ready,frames=rows,trace=trace)),flush=True)
    ref=read_pfm(path("ref"))
    for mode in modes[:-1]:
        x=read_pfm(path(mode))
        print(json.dumps(dict(api=api,mode=mode,rmse=float(np.sqrt(np.mean((x-ref)**2))))))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene",type=Path)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--repeats",type=int,default=5)
    parser.add_argument("--normal",action="store_true",help="scene has packed Studio glass normals")
    args=parser.parse_args()
    if args.repeats<1:
        parser.error("expected positive repeats")
    os.environ["RT_STUDIO_GLASS"]="1"
    for backend in ("dxr","vulkan"):
        measure(backend,args.scene,args.folder,args.repeats,args.normal)
