"""Hold out duty 45 from studio_contention.py. Offline counterfactual only."""
import json
from pathlib import Path
import re
import sys
import time
import numpy as np


def data(api,folder,duty,reverse=False):
    rows=[]
    for i in range(4):
        log=(folder/f"load{duty}r{i}-{api}.log").read_text()
        row=json.loads(log.splitlines()[-1])
        assert row["spp"]==12 and row["api"]==api
        pressure=re.search(r"studio_pressure_percent=(\d+)",log)
        rows.append(dict(duty=duty,auto=(i in (1,2))!=reverse,gpu=row["gpu_ms"],sha=row["sha256"],
                         pressure=int(pressure[1]) if pressure else None))
    assert len(set(r["sha"] for r in rows))==1
    return rows


def phi(x):
    return np.maximum([1.,x/100,(x-45)/100,(x-80)/100],0)


if __name__=="__main__":
    for api in ("dxr","vulkan"):
        training=[data(api,Path(sys.argv[1]),k) for k in (0,85)]
        test=data(api,Path(sys.argv[2]),45)
        trials=[test]
        if len(sys.argv)>3:
            reverse=data(api,Path(sys.argv[3]),45,True)
            assert test[0]["sha"]==reverse[0]["sha"]
            trials.append(reverse)
        t=time.perf_counter_ns()
        x,y=[],[]
        for group in training:
            for j in (1,2):
                x.append(phi(group[j]["pressure"]))
                y.append(group[j]["gpu"]-group[0 if j==1 else 3]["gpu"])
        x=np.array(x)
        w=np.linalg.solve(x.T@x+.1*np.eye(4),x.T@y)
        fit=(time.perf_counter_ns()-t)/1e6
        t=time.perf_counter_ns()
        for _ in range(5000):
            for j in (1,2):
                choice=phi(test[j]["pressure"])@w<0
        us=(time.perf_counter_ns()-t)/1e7
        for mode in ("fixed","auto","network"):
            chosen=[]
            for trial in trials:
                for pair in (trial[:2],trial[2:]):
                    fixed,adaptive=sorted(pair,key=lambda r:r["auto"])
                    auto=mode=="auto" or (mode=="network" and phi(adaptive["pressure"])@w<0)
                    chosen.append((adaptive if auto else fixed)["gpu"])
            ms=np.array(chosen)+((us/1000) if mode=="network" else 0)
            print(json.dumps(dict(api=api,mode=mode,fit_ms=fit,choice_us=us,
                gpu_ms=chosen,p95=float(np.quantile(ms,.95)),over500=float((ms>500).mean()),
                inputs=training+trials if mode=="network" else [])))
