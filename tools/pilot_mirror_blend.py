"""Independent pilot estimates, no reference during fitting. Run without --pairs."""
import json
import time
import numpy as np
from bench_reflection import root,render,read_pfm,err

def fit(samples):
    k,h,valid=[np.asarray(x) for x in zip(*samples)]
    valid=valid[...,None]
    count=valid.sum(0)
    def mean(x):
        return (valid*x).sum(0)/np.maximum(count,1)
    def cov(x,y):
        return ((valid*(x-mean(x))*(y-mean(y))).sum(0)/np.maximum(count-1,1)).sum(-1,keepdims=True)
    a,b,c=cov(k,k),cov(h,h),cov(k,h)
    bias2=np.maximum(0,(mean(h-k)**2).sum(-1,keepdims=True)-(a+b-2*c)/np.maximum(count,1))
    weights={}
    for label,cross,offset in (("independent",0,0),("cov",c,0),("bias",0,bias2),("both",c,bias2)):
        den=a+b-2*cross+offset
        w=np.divide(a-cross,den,out=np.zeros_like(a),where=(den>1e-10)&(count>=3))
        weights[label]=np.clip(w,0,1)
    return weights

def sample(name,seed):
    k=render(name,seed+1,4,True,runs=1)[0]
    h,valid,*_=render(name,seed+1,4,True,3,3,"base",1,edge=True)
    return k.astype(float),h.astype(float),valid

rows=[]
names=("camera","target","enter")
training={name:[] for name in names}
for seed in (409,521,613,719,71,153,281):
    render("base",seed,16,True,runs=1)[0].astype("<f4").tofile(root/"prev.raw")
    for name in names:
        k,h,mask=sample(name,seed)
        if seed>400:
            training[name].append((k,h,mask))
            continue
        t=time.perf_counter()
        weights=fit(training[name])
        cost=(time.perf_counter()-t)*1000
        ref=read_pfm(root/(name+"-mi.pfm"))
        for label,w in weights.items():
            x=np.where(mask[...,None],k+w*(h-k),k)
            assert np.isfinite(x).all() and np.all(x[~mask]==k[~mask])
            w.astype("<f4").tofile(root/"beta.raw")
            gpu,used,_,t=render(name,seed+1,4,True,9,3,"base",19,edge=True)
            assert np.array_equal(mask,used)
            np.testing.assert_allclose(gpu,x,atol=2e-6,rtol=1e-5)
            rows.append(dict(samples=t.tolist(),scene=name,seed=seed,mode=label,full=err(x,ref),roi=err(x[mask],ref[mask]),
                             fresh=err(k,ref),fit_all_ms=cost,nonzero=int((w[mask]>0).sum()),
                             large=int((abs(x-ref)[mask].max(-1)>.1).sum())))
    print(seed,flush=True)
(root/"pilot-blend.json").write_text(json.dumps(rows,indent=1)+"\n")
for name in names:
    for label in weights:
        g=[r for r in rows if r["scene"]==name and r["mode"]==label]
        print(name,label,*[round(float(np.mean([r[key] for r in g])),6) for key in ("full","roi","nonzero","large","fit_all_ms")])
