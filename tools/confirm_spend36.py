"""Independent validation of the configurations selected in bench_spend36."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root
import json
import numpy as np

folder = root/"shift"
seeds = tuple(range(10001,10013))

def confirm(device):
    tag = "confirm"+device
    if device=="cpu":
        candidate = methods["p3Shift"]+" --clear-segments"
        count = 10
        baseline = methods["cv"]
    else:
        candidate = methods["p2Shift"]+" --sample-lanes 4"
        count = 12
        baseline = methods["cv"]+" --sample-lanes 4"
    run(tag,{"base":baseline,"trial":candidate},seeds,devices=(device,),
        spp={"base":8,"trial":count},path=folder/"shift.rt",folder=folder,ref_spp=1024)
    summarize(tag,folder,1024)
    rows = json.loads((folder/f"{tag}.json").read_text())
    pairs = {(r["seed"],r["method"]):r for r in rows}
    def times(m):
        return np.array([np.median(pairs[s,m]["ms"]) for s in seeds])
    ratios = times("base")/times("trial")
    # Resample whole seeds, never individual draws from the same process.
    samples = np.random.default_rng(73).choice(ratios,(20000,len(seeds)),replace=True)
    report = dict(ratios=ratios.tolist(), median=float(np.median(ratios)),
                  wins=int((ratios>1).sum()),
                  bootstrap95=np.quantile(np.median(samples,axis=1),[.025,.975]).tolist())
    (folder/f"{tag}-pairs.json").write_text(json.dumps(report,indent=1)+"\n")
    print(device,report,flush=True)

if __name__=="__main__":
    for d in ("cpu","gpu"):
        confirm(d)
