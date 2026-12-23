"""Run with --pairs, after bench_reflection.py --refs."""
from bench_reflection import root,render,read_pfm,err
import numpy as np
import json,random,sys

assert "--pairs" in sys.argv
rows=[]
for seed in (71,153,281,853,907,977):
    render("base",seed,16,True,runs=1)[0].astype("<f4").tofile(root/"prev.raw")
    for name in ("camera","target","enter"):
        ref=read_pfm(root/(name+"-mi.pfm"))
        fresh=render(name,seed+1,4,True,runs=1)[0]
        hist,mask,*_=render(name,seed+1,4,True,3,3,"base",1,edge=True)
        modes=[5,11,12,13]
        random.Random(seed+len(name)).shuffle(modes)
        bounce=None
        for mode in modes:
            x,used,rays,t=render(name,seed+1,4,True,mode,3,"base",31,edge=True)
            meta=json.loads((root/"test.pfm.json").read_text())
            b=np.asarray(meta["baseline_ms"])
            assert b.shape==t.shape and np.array_equal(used,mask)
            if bounce is None: bounce=rays
            assert rays==bounce
            assert np.isfinite(x).all()
            np.testing.assert_allclose(x[~mask],fresh[~mask],atol=2e-6)
            # Recover the scalar blend coefficient from RGB and check all channels.
            d=(hist-fresh).astype(float)
            den=(d*d).sum(-1)
            beta=np.divide((d*(x-fresh)).sum(-1),den,out=np.zeros_like(den),where=den>1e-12)
            cap=.5 if mode in (5,11) else .8
            beta=np.where(mask,np.clip(beta,0,cap),0)
            if mode==5: beta[mask]=.5
            np.testing.assert_allclose(x,fresh+d*beta[...,None],atol=2e-6,rtol=1e-5)
            rows.append(dict(scene=name,seed=seed,mode=mode,full=err(x,ref),fresh=err(fresh,ref),
                roi=err(x[mask],ref[mask]),large=int((abs(x-ref)[mask].max(-1)>.1).sum()),
                bounce=rays,wall=t[:,1].tolist(),gpu=t[:,0].tolist(),baseline=b[:,0].tolist()))
    print(seed,flush=True)
    (root/"moments.json").write_text(json.dumps(rows,indent=1)+"\n")
for name in ("camera","target","enter"):
    for m in (5,11,12,13):
        g=[r for r in rows if r["scene"]==name and r["mode"]==m]
        t,b=[np.concatenate([r[k] for r in g]) for k in ("gpu","baseline")]
        print(name,m,np.round([*[np.mean([r[k] for r in g]) for k in ("full","roi","large")],
              np.median(t),np.median(t/b)],6))
