"""Independent quality thresholds for a 36-light static scene, 2 to 16 spp."""
from bench_light36 import run,qmc
from bench_grid36 import grid
from bench_coverage36 import hard
from summarize_light36 import summarize
from bench_light36 import root,json
import numpy as np

seeds=(1201,1303,1451,1549,1613,1741,1871,1999)
plain=grid+" --guard-cv"
joint=plain+hard+" --terminal-nee"
methods={"baseline":qmc,"grid":grid,"short":joint.replace("--path-sobol","--path-mode select")}
spp=dict.fromkeys(methods,16)
for name,flags,counts in (("cv",plain,(4,8,16)),("rr",joint,(2,4,8,16))):
    for n in counts:
        key=name+str(n)
        methods[key]=flags
        spp[key]=n

def report_thresholds():
    r=json.loads((root/"curve.json").read_text())
    for d in ("cpu","gpu"):
        for target in (.04,.025,.02):
            g=[]
            for key in methods:
                trials=[x for x in r if x["device"]==d and x["method"]==key]
                if len(trials)==len(seeds) and max(x["l2"] for x in trials)<=target:
                    g.append((np.median([np.median(x["ms"]) for x in trials]),key))
            print(d,target,sorted(g))

if __name__=="__main__":
    run("curve",methods,seeds,spp=spp)
    summarize("curve")
    report_thresholds()
