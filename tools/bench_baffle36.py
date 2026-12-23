"""Larger 36-light stress case with a baffle and reflective sphere."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root, scene
import json
import numpy as np

folder = root/"baffle"
path = folder/"baffle.rt"
seeds = (7013,7151,7211,7331)

def prepare():
    folder.mkdir(exist_ok=True)
    text = scene.read_text().replace("size 64 64","size 256 256")
    text = text.replace("sphere cool 0 0.29 0 0.29", "material silver mirror 0.9 0.9 0.9\nsphere silver 0 0.55 0 0.55")
    assert "sphere silver" in text
    path.write_text(text.rstrip()+"\nquad wall -1.8 0 -1.6  0 1.9 0  0 0 3.2\n")

def main():
    prepare()
    primary = {m:methods[m] for m in ("cv","rr","shift","p2Joint","p3Shift")}
    for d in ("cpu","gpu"):
        tag = "baffle"+d
        cases = primary.copy()
        if d=="gpu":
            cases.update({f"lane{n}":methods["p3Shift"]+f" --sample-lanes {n}" for n in (2,4)})
            cases["cv4lane"] = methods["cv"]+" --sample-lanes 4"
        run(tag,cases,seeds,devices=(d,),spp=8,path=path,folder=folder,ref_spp=1024)
        summarize(tag,folder,1024)
        if d=="gpu":
            rows = json.loads((folder/f"{tag}.json").read_text())
            bykey = {(r["seed"],r["method"]):r for r in rows}
            for seed in seeds:
                for a,b in (("p3Shift","lane2"),("p3Shift","lane4"),("cv","cv4lane")):
                    for k in ("bounce","shadow"):
                        assert bykey[seed,a][k] == bykey[seed,b][k]
                    x,y = (np.load(folder/f"{tag}-{d}-{m}-{seed}.npy") for m in (a,b))
                    np.testing.assert_allclose(x,y,atol=1e-5,rtol=1e-5)
                    bykey[seed,b]["max_diff"]=float(np.max(abs(x-y)))
            (folder/f"{tag}.json").write_text(json.dumps(rows,indent=1)+"\n")

if __name__ == "__main__":
    main()
