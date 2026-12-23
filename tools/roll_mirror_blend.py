"""24 frames with repeated poses to inspect post-change decay. No process timing."""
import json
import numpy as np
from bench_reflection import root,render,read_pfm

poses=["base","camera","base","target","base","enter","base","enter"]
history={}
rows=[]
prev_error={}
for t in range(24):
    name=poses[t//3]
    old=poses[max(0,t-1)//3]
    ref=read_pfm(root/(name+"-mi.pfm"))
    fresh,_,_,_=render(name,1001+t,4,True,runs=1)
    for mode in (0,3,5,7):
        img=fresh
        gpu=[]
        if mode and t:
            history[mode].astype("<f4").tofile(root/"prev.raw")
            img,_,_,samples=render(name,1001+t,4,True,mode,3,old,9,edge=True)
            gpu=samples[:,0].tolist()
        history[mode]=img
        e=img-ref
        rows.append(dict(frame=t,pose=name,mode=mode,gpu=gpu,
            full=float(np.linalg.norm(e)/np.linalg.norm(ref)),
            diff=float(np.sqrt(np.mean((e-prev_error.get(mode,e))**2))),
            large=int((abs(e).max(-1)>.1).sum())))
        prev_error[mode]=e
    if t%3==2:
        print(t,name,flush=True)
        (root/"rollout.json").write_text(json.dumps(rows,indent=1)+"\n")
for mode in history:
    g=[r for r in rows if r["mode"]==mode and r["frame"]>=3]
    print(mode,*[np.mean([r[k] for r in g]) for k in ("full","diff","large")])
