"""Scale the same continuous fields beyond the renderer's fixed 33^3 grid."""
from pathlib import Path
import json, statistics, subprocess
import numpy as np

ROOT = Path("out/nanovdb")
SEEDS = (510, 517, 523, 541, 557)

def fields(n):
    z, y, x = np.mgrid[0:n, 0:n, 0:n] * (32.0/(n-1))
    return {
        "cloud": (6*np.maximum(0, 1-((x-12)**2+(y-18)**2+(z-23)**2)/64)
                  + 4*np.maximum(0, 1-((x-22)**2+(y-13)**2+(z-13)**2)/36)).astype("<f4"),
        "dense": (.25+(x+2*y+3*z)/192).astype("<f4"),
    }

def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    rows=[]
    for n in (65, 129):
        for name, density in fields(n).items():
            path=ROOT/f"{name}-{n}.bin"
            density.tofile(path)
            for seed in SEEDS:
                row=json.loads(subprocess.check_output(
                    ["out/nanovdb_probe.exe", str(path), str(seed), str(n)], text=True))
                if row["dense_bytes"] != density.nbytes or row["max_transmittance_diff"] > 1e-6:
                    raise AssertionError((n, name, seed, row))
                if row["max_abs_sample_diff"] > 2e-6:
                    raise AssertionError((n, name, seed, row))
                row.update(n=n, field=name, seed=seed)
                rows.append(row)
            group=[r for r in rows if r["n"]==n and r["field"]==name]
            med=lambda key: statistics.median(r[key] for r in group)
            print(n,name,"dense/Nano bytes",density.nbytes,med("nanovdb_bytes"),
                  "build ms",round(med("build_ms"),3),
                  "point dense/Nano ms",round(med("dense_sample_ms"),3),round(med("nanovdb_sample_ms"),3),
                  "integral dense/Nano ms",round(med("dense_integral_ms"),3),round(med("nanovdb_integral_ms"),3),
                  flush=True)
            (ROOT/"scale.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf-8")

if __name__=="__main__": main()
