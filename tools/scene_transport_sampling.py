"""Compare center-point and random patch-pair sampling with independent references."""
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"]="1"
os.environ["OMP_NUM_THREADS"]="1"
import numpy as np
from scene_transport_analyze import read


def build(exe,scene,path,cells,samples,seed):
    start=time.perf_counter()
    run=subprocess.run([exe,scene,path,str(cells),str(samples),str(seed)],
                       capture_output=True,text=True,check=True)
    wall=(time.perf_counter()-start)*1000
    text=run.stdout
    rays=int(re.search(r"\brays=(\d+)",text).group(1))
    cpu=float(re.search(r"\bbuild_ms=([0-9.eE+-]+)",text).group(1))
    e,k,_=read(path)
    if np.max(np.abs(np.linalg.eigvals(k)))>=1:
        raise ValueError("sampled transport operator is not convergent")
    return e,k,dict(rays=rays,build_ms=cpu,process_ms=wall)


def solve(e,k):
    return np.linalg.solve(np.eye(len(e))-k,e)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--exe",type=Path,default=Path("build/rt_scene_transport_matrix.exe"))
    p.add_argument("--scene",type=Path,default=Path("scenes/cornell.rt"))
    p.add_argument("--output",type=Path,default=Path("out/scene-sampling"))
    p.add_argument("--cells",type=int,default=4)
    p.add_argument("--reference-samples",type=int,default=512)
    p.add_argument("--reference-seeds",type=int,nargs=2,default=[9011,9029])
    args=p.parse_args()
    if not 2<=args.reference_samples<=4096 or args.reference_seeds[0]==args.reference_seeds[1]:
        p.error("references need 2..4096 samples and two distinct seeds")
    args.output.mkdir(parents=True,exist_ok=True)
    temp=args.output/"matrix.bin"
    refs=[]
    for seed in args.reference_seeds:
        e,k,meta=build(args.exe,args.scene,temp,args.cells,args.reference_samples,seed)
        refs.append((solve(e,k),meta))
    reference=(refs[0][0]+refs[1][0])*.5
    noise=float(np.linalg.norm(refs[0][0]-refs[1][0])/np.linalg.norm(reference))
    report=dict(cells=args.cells,reference_samples=args.reference_samples,reference_seeds=args.reference_seeds,
                reference_pair_relative=noise,reference_metadata=[x[1] for x in refs],methods={})
    for samples in (1,4,16,64,256):
        trials=[]
        for seed in (1103,1201,1301,1409,1511):
            e,k,meta=build(args.exe,args.scene,temp,args.cells,samples,seed)
            result=solve(e,k)
            meta["seed"]=seed
            meta["relative_l2"]=float(np.linalg.norm(result-reference)/np.linalg.norm(reference))
            trials.append(meta)
        report["methods"][str(samples)]=trials
        print(samples,"median error",round(float(np.median([v["relative_l2"] for v in trials])),6),
              "rays",int(np.median([v["rays"] for v in trials])),
              "build_ms",round(float(np.median([v["build_ms"] for v in trials])),4),flush=True)
    (args.output/"sampling.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print("reference pair relative",round(noise,6),flush=True)


if __name__=="__main__":
    main()
