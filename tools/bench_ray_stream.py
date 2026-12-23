"""Crossover on recorded, identical FP64 camera, continuation and visibility rays."""
from pathlib import Path
import subprocess
import json
import numpy as np
from bench_faces import mesh
from bench_sphere4 import scenes
from bench_embree import root, build, seeds

classes=("primary","indirect","shadow")

def inputs():
    data={k: Path("scenes",k+".rt").read_text() for k in ("many_lights","specular","triangles")}
    data.update(scenes(),mesh=mesh())
    return data

def summarize(trials):
    records=[]
    for kind in classes:
        engines=trials[0][kind]["backends"]
        for index,backend in enumerate(engines):
            ts,ratios=[],[]
            for t in trials:
                q=t[kind]
                ms=np.array([[v for k,v in sorted(row)] for row in q["rounds"]])
                ts.append(1e6*np.median(ms[:,index])/q["count"])
                ratios.append(np.median(ms[:,0]/ms[:,index]))
            details=[r[kind]["backends"][index] for r in trials]
            record=dict(kind=kind,engine=backend["name"],ns=np.median(ts),
                        speedup=np.median(ratios),ratios=ratios,
                        rays=sum(t[kind]["count"] for t in trials))
            for key in ("miss","extra","other","wrong_base_id","wrong_test_id","near_start",
                        "near_end","extra_light","extra_sphere"):
                record[key]=sum(b.get(key,0) for b in details)
            for key in ("max_t","max_normal"):
                record[key]=max(b.get(key,0) for b in details)
            records.append(record)
    return records

def measure(name,text,folder,spp=8,rounds=16,trial_seeds=seeds[:5],extra=()):
    path=folder/(name+".rt")
    path.write_text(text)
    out=folder/(name+"-current.json")
    trials=[]
    for seed in trial_seeds:
        mode="grid" if name=="many_lights" else "power"
        subprocess.run([build/"rt_ray_stream",path,out,str(seed),str(spp),str(rounds),mode,*extra],
                       check=True,stdout=subprocess.DEVNULL)
        result=json.loads(out.read_text())
        original=root/("cornell" if name=="room" else name)/"rows.json"
        if original.exists() and spp==8:
            rows=json.loads(original.read_text())
            prior=next((r for r in rows if r["seed"]==seed and r["label"]=="bvh8"),None)
            if prior:
                for kind,key in zip(classes,("primary","bounce","shadow")):
                    assert result[kind]["count"]==prior[key],(name,seed,kind)
        trials.append(result)
    summary=summarize(trials)
    (folder/(name+".json")).write_text(json.dumps(dict(trials=trials,summary=summary),indent=1)+"\n")
    print(name,[(r["kind"],round(r["speedup"],3),r["miss"],r["extra"],r["other"],r["extra_light"])
                for r in summary if r["engine"]=="native"],flush=True)

if __name__=="__main__":
    folder=root/"streams"
    folder.mkdir(exist_ok=True)
    for name,text in inputs().items():
        measure(name,text,folder)
