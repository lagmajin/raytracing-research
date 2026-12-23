"""Spend a fixed eight-spp CV time budget on actual integer sample counts."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root
import json
import numpy as np

seeds=(9001,9103,9209,9323)

def trial(n, folder, path, device):
    lanes = " --sample-lanes 4" if n==128 and device=="gpu" else ""
    tag=f"spend{n}{device}"
    cases={"cv8":methods["cv"]+lanes}
    if lanes:
        cases["serial8"]=methods["cv"]
    for depth in (2,3):
        for spp in (10,12):
            cases[f"d{depth}n{spp}"]=methods[f"p{depth}Shift"]+lanes
    for key in ("d2n10","d3n10"):
        cases[key+"c"]=cases[key]+" --clear-segments"
    counts={k:12 if "n12" in k else 10 if "n10" in k else 8 for k in cases}
    run(tag,cases,seeds,devices=(device,),spp=counts,path=path,folder=folder,ref_spp=1024)
    for k in ("d2n10","d3n10"):
        for seed in seeds:
            def read(key):
                return np.load(folder/f"{tag}-{device}-{key}-{seed}.npy")
            np.testing.assert_array_equal(read(k),read(k+"c"))
    summarize(tag,folder,1024)
    results=json.loads((folder/f"{tag}-summary.json").read_text())
    ref=next(r for r in results if r["method"]=="cv8")
    for r in results:
        if all(r[k]<ref[k] for k in ("ms","full","lower","variance","lower_variance")):
            print("strict",tag,r["method"],ref["ms"]/r["ms"],flush=True)

if __name__=="__main__":
    for n,sub in [(128,"shift"),(256,"baffle")]:
        for d in ("cpu","gpu"):
            trial(n,root/sub,root/sub/f"{sub}.rt",d)
