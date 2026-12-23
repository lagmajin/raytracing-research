"""Independent validation of the configurations selected in bench_spend36."""
from bench_digit36 import methods, run, summarize
from bench_light36 import root
import json
import numpy as np


def confirm(device, baffle=False):
    tag = ("verify256" if baffle else "confirm")+device
    folder = root/("baffle" if baffle else "shift")
    seeds = tuple(range(11001,11009)) if baffle else tuple(range(10001,10013))
    if device=="cpu" or baffle:
        candidate = methods["p3Shift"]+" --clear-segments"
        count = 10
        baseline = methods["cv"]
    else:
        candidate = methods["p2Shift"]+" --sample-lanes 4"
        count = 12
        baseline = methods["cv"]+" --sample-lanes 4"
    run(tag,{"base":baseline,"trial":candidate},seeds,devices=(device,),
        spp={"base":8,"trial":count},path=folder/("baffle.rt" if baffle else "shift.rt"),folder=folder,ref_spp=1024)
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
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--baffle",action="store_true")
    args=parser.parse_args()
    for d in ("cpu","gpu"):
        confirm(d,args.baffle)
