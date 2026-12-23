"""Paired dynamic mirror tests without pilot rays."""
from bench_reflection import render,root,err,read_pfm
import json,random,sys
import numpy as np
assert "--pairs" in sys.argv
rows=[]
for seed in (811,919,1033):
    render("base",seed,16,True,runs=3)[0].astype("<f4").tofile(root/"prev.raw")
    for name in ("camera","target","enter"):
        ref=read_pfm(root/(name+"-mi.pfm"))
        fresh=render(name,seed+1,4,True,runs=3)[0]
        order=[5,10,11]
        random.Random(seed+len(name)).shuffle(order)
        check=None
        for mode in order:
            x,mask,rays,t=render(name,seed+1,4,True,mode,3,"base",31,edge=True)
            meta=json.loads((root/"test.pfm.json").read_text())
            base=np.asarray(meta["baseline_ms"])
            assert t.shape==base.shape and np.array_equal(x[~mask],fresh[~mask])
            if check is not None:
                assert np.array_equal(check[0],mask) and check[1]==rays
            check=(mask,rays)
            rows.append(dict(seed=seed,scene=name,mode=mode,full=err(x,ref),fresh=err(fresh,ref),
                roi=err(x[mask],ref[mask]),rays=rays,large=int((abs(x-ref).max(-1)>.1).sum()),
                gpu=t[:,0].tolist(),wall=t[:,1].tolist(),baseline=base[:,0].tolist()))
    (root/"risk.json").write_text(json.dumps(rows,indent=1)+"\n")
for name in ("camera","target","enter"):
    for mode in (5,10,11):
        g=[r for r in rows if r["scene"]==name and r["mode"]==mode]
        print(name,mode,*[round(float(np.mean([r[k] for r in g])),6) for k in ("fresh","full","roi","large","rays")],
              *[np.median([r[k] for r in g]) for k in ("gpu","baseline","wall")])
