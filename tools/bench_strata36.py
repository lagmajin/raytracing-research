"""Do stateless shadow strata work with path truncation and split GPU samples?"""
from bench_digit36 import methods, run, summarize
from bench_light36 import root, scene
import numpy as np
import json

p = methods["p3Shift"]
thin = p + " --strata-shadow --shadow-roulette "
base = {"cv":methods["cv"],"p3":p,"old":methods["p3Joint"],"s10":thin+"0.10",
        "s20":thin+"0.20","s35":thin+"0.35","clear":p+" --clear-segments"}
seeds = (8009,8123,8231,8311,8423,8537)

def main():
    for d in ("cpu","gpu"):
        tag = "strata"+d
        cases = base.copy()
        if d=="gpu":
            for k in ("cv","p3","s10","s20","clear"):
                cases[k+"L"] = base[k]+" --sample-lanes 4"
        run(tag,cases,seeds,devices=(d,),spp=8)
        summarize(tag)
        rows = json.loads((root/f"{tag}.json").read_text())
        bykey = {(r["seed"],r["method"]):r for r in rows}
        for seed in seeds:
            def image(key):
                return np.load(root/f"{tag}-{d}-{key}-{seed}.npy")
            np.testing.assert_array_equal(image("clear"),image("p3"))
            for k in cases:
                if not k.endswith("L"):
                    continue
                for field in ("bounce","shadow"):
                    assert bykey[seed,k][field] == bykey[seed,k[:-1]][field]
                x,y = image(k),image(k[:-1])
                np.testing.assert_allclose(x,y,atol=1e-5,rtol=1e-5)
                bykey[seed,k]["max_diff"]=float(np.max(abs(x-y)))
        (root/f"{tag}.json").write_text(json.dumps(rows,indent=1)+"\n")

if __name__=="__main__":
    main()
