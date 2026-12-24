"""Paired CPU feasibility probe for NanoVDB v14.0.0 on the current 33^3 fields."""
from pathlib import Path
import json, random, statistics, subprocess
import numpy as np

ROOT = Path("out/nanovdb")
SEEDS = (510, 517, 523, 541, 557, 563, 577, 587, 601, 613)

def fields():
    z, y, x = np.mgrid[0:33, 0:33, 0:33]
    return {
        "cloud": (6*np.maximum(0, 1-((x-12)**2+(y-18)**2+(z-23)**2)/64)
                  + 4*np.maximum(0, 1-((x-22)**2+(y-13)**2+(z-13)**2)/36)).astype("<f4"),
        "dense": (.25+(x+2*y+3*z)/192).astype("<f4"),
    }

def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    rows=[]
    for name, density in fields().items():
        path=ROOT/f"{name}.bin"
        density.tofile(path)
        for seed in SEEDS:
            result=json.loads(subprocess.check_output(
                ["out/nanovdb_probe.exe", str(path), str(seed)], text=True))
            if result["dense_bytes"] != density.nbytes:
                raise AssertionError((name, seed, result["dense_bytes"], density.nbytes))
            if result["max_abs_sample_diff"] > 2e-6 or result["sample_rmse"] > 1e-6:
                raise AssertionError((name, seed, result))
            if result["max_transmittance_diff"] > 1e-6:
                raise AssertionError((name, seed, result))
            result.update(field=name, seed=seed)
            rows.append(result)
        group=[r for r in rows if r["field"]==name]
        ratios=[r["dense_sample_ms"]/r["nanovdb_sample_ms"] for r in group]
        print(name,
              "build_ms", round(statistics.median(r["build_ms"] for r in group),3),
              "dense/Nano bytes", density.nbytes, statistics.median(r["nanovdb_bytes"] for r in group),
              "Nano/(dense+hierarchy)", round(statistics.median(r["nanovdb_bytes"] for r in group)/(density.nbytes+37449),3),
              "sample dense/Nano ms", round(statistics.median(r["dense_sample_ms"] for r in group),3), round(statistics.median(r["nanovdb_sample_ms"] for r in group),3),
              "dense/Nano speed ratio", round(statistics.median(ratios),3), "dense wins", sum(x<1 for x in ratios), "/",len(ratios),
              "integral dense/Nano ms", round(statistics.median(r["dense_integral_ms"] for r in group),3),
              round(statistics.median(r["nanovdb_integral_ms"] for r in group),3),
              "max ΔTr", max(r["max_transmittance_diff"] for r in group), flush=True)
    (ROOT/"results.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf-8")

if __name__=="__main__": main()
