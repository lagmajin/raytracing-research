"""Two-frame dynamic mirror tests. Reproduce inputs via bench_reflection.py --refs."""
import json,random,sys
import numpy as np
from bench_reflection import root, render, read_pfm, masks, err, N

assert N==192 and "--pairs" in sys.argv
edge="--edge" in sys.argv
rows=[]
for seed in (71,153,281):
    old=render("base",seed,16,True,runs=3)[0]
    old.astype("<f4").tofile(root/"prev.raw")
    for name in ("camera","target","enter"):
        ref=read_pfm(root/(name+"-mi.pfm"))
        sphere,cube=masks(name)
        fresh=render(name,seed+1,4,True,runs=3)[0]
        order=[3,5,6,7,8]
        random.Random(seed+len(name)).shuffle(order)
        runs={}
        for mode in order:
            x,used,rays,t=render(name,seed+1,4,True,mode,3,"base",31,edge=edge)
            meta=json.loads((root/"test.pfm.json").read_text())
            baseline=np.asarray(meta["baseline_ms"])
            assert baseline.shape==t.shape and used.any()
            runs[mode]=(x,used,rays,t,baseline)
        hist,mask,*_=runs[3]
        d=fresh-hist
        r=(d*d).sum(-1,keepdims=True)
        v=np.maximum(1e-6,.01*(hist*hist).sum(-1,keepdims=True))
        for mode,(x,used,rays,t,b) in runs.items():
            assert np.array_equal(mask,used)
            w={3:1,5:.5,6:.8,7:v/(1.25*v+r),8:(r<.0004)}[mode]
            expected=np.where(mask[...,None],fresh-w*d,fresh)
            np.testing.assert_allclose(x,expected,atol=2e-6,rtol=1e-5)
            delta=x-ref
            rows.append(dict(scene=name,seed=seed,mode=mode,accepted=int(mask.sum()),
                bounce=rays,full=err(x,ref),fresh=err(fresh,ref),sphere=err(x[sphere],ref[sphere]),
                cube=err(x[cube],ref[cube]),bias=float(delta.mean()),roi=err(x[mask],ref[mask]),
                roi_fresh=err(fresh[mask],ref[mask]),large=int((abs(delta[mask]).max(-1)>.1).sum()),
                gpu=t[:,0].tolist(),wall=t[:,1].tolist(),base_gpu=b[:,0].tolist(),base_wall=b[:,1].tolist()))
        print(name,seed,mask.sum(),flush=True)
        (root/("blend-edge.json" if edge else "blend.json")).write_text(json.dumps(rows,indent=1)+"\n")
