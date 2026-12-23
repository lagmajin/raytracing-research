"""GPU sample-lane reduction. Verify every image and per-frame ray counts."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root, scene
import numpy as np
import json

def lanes(folder, path, tag, ref_spp, seeds, extra=None):
    variants = {m:methods[m] for m in ("cv","p3Shift")}
    variants.update(extra or {})
    cases = {f"{m}_{n}":v+f" --sample-lanes {n}" for m,v in variants.items() for n in (1,2,4)}
    run(tag,cases,seeds,devices=("gpu",),spp=8,path=path,folder=folder,ref_spp=ref_spp)
    data = json.loads((folder/f"{tag}.json").read_text())
    lookup = {(r["method"],r["seed"]):r for r in data}
    for seed in seeds:
        for m in variants:
            def image(n):
                return np.load(folder/f"{tag}-gpu-{m}_{n}-{seed}.npy")
            baseline = image(1)
            for n in (2,4):
                test = image(n)
                r = lookup[(f"{m}_{n}",seed)]
                r["max_diff"] = float(np.max(abs(test-baseline)))
                for key in ("bounce","shadow"):
                    assert r[key] == lookup[(m+"_1",seed)][key], (m,n,key)
                np.testing.assert_allclose(test,baseline,rtol=1e-5,atol=1e-5)
    (folder/f"{tag}.json").write_text(json.dumps(data,indent=1)+"\n")
    summarize(tag,folder,ref_spp)

if __name__=="__main__":
    seeds = (6007,6121,6211,6343)
    lanes(root,scene,"lanes",4096,seeds,
          {"tile":methods["cv"]+" --sample-budget out/light36/budget-16.raw"})
    lanes(root/"shift",root/"shift"/"shift.rt","lanes128",1024,seeds)
