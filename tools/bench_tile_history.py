"""Test independent tile statistics on held-out dynamic mirror pairs."""
from bench_reflection import root,render,read_pfm,err,N
import numpy as np
import json,time

names=("camera","target","enter")
train=(409,521,613,719)
tile_seed=823
test=(71,153,281)
cache=root/"tile"
cache.mkdir(exist_ok=True)

def acquire(seed):
    prev=render("base",seed,16,True,runs=1)[0]
    prev.astype("<f4").tofile(root/"prev.raw")
    for name in names:
        k=render(name,seed+1,4,True,runs=1)[0]
        h,m,*_=render(name,seed+1,4,True,3,3,"base",1,edge=True)
        np.savez(cache/f"{name}{seed}.npz",k=k,h=h,m=m)
    print("pair",seed,flush=True)
    return prev

def load(name,seed):
    with np.load(cache/f"{name}{seed}.npz") as r:
        return r["k"].astype(float),r["h"].astype(float),r["m"]

def moments(k,h):
    return np.stack([(a*b).sum(-1) for a,b in ((k,k),(h,h),(k,h))],axis=-1)

def fit(name):
    k,h,m=map(np.array,zip(*(load(name,s) for s in train)))
    x,y,valid=load(name,tile_seed)
    t=time.perf_counter()
    a,b=k.mean(0),h.mean(0)
    hist=moments(k-a,h-b).sum(0)/3
    # Only combine a complete horizontal 8-pixel tile and four valid pairs.
    complete=m.all(0)
    good=valid.reshape(N,-1,8).all(-1).repeat(8,axis=1)&complete
    def diff(z):
        return np.diff(z.reshape(N,-1,8,3),n=2,axis=2)
    tile=(moments(diff(x),diff(y)).mean(2)/6).repeat(8,axis=1)
    def beta(v):
        u,w,c=np.moveaxis(v,-1,0)
        noise=np.maximum(u+w-2*c,0)
        offset=np.maximum(((a-b)**2).sum(-1)-noise/4,0)
        den=noise+offset
        ratio=np.divide(u-c,den,out=np.full_like(u,.5),where=den>1e-10)
        return np.where(complete,np.clip(ratio,0,1),.5)
    choices={"fixed":np.full((N,N),.5)}
    for label,w in (("history",0),("tile",1),("naive",2/3),("corrected",9/17)):
        choices[label]=beta(np.where(good[...,None],hist+w*(tile-hist),hist))
    return choices,good,1000*(time.perf_counter()-t)

def evaluate():
    rows=[]
    weights={name:fit(name) for name in names}
    for seed in test:
        acquire(seed)
        for name in names:
            k,h,mask=load(name,seed)
            ref=read_pfm(root/(name+"-mi.pfm")).astype(float)
            choices,good,cost=weights[name]
            for label,w in choices.items():
                y=np.where(mask[...,None],k+w[...,None]*(h-k),k)
                row=dict(scene=name,seed=seed,method=label,accepted=int(mask.sum()),
                         eligible=int((good&mask).sum()),fit_all_ms=cost,full=err(y,ref),
                         fresh=err(k,ref),roi=err(y[mask],ref[mask]),
                         large=int((np.abs(y-ref)[mask].max(-1)>.1).sum()))
                if label in ("fixed","corrected"):
                    w.astype("<f4").tofile(root/"beta.raw")
                    gpu,used,_,times=render(name,seed+1,4,True,9,3,"base",19,edge=True)
                    assert np.array_equal(used,mask)
                    np.testing.assert_allclose(gpu,y,atol=2e-6,rtol=1e-5)
                    row["times"]=times.tolist()
                rows.append(row)
        (root/"tile.json").write_text(json.dumps(rows,indent=1)+"\n")
    for name in names:
        for label in choices:
            g=[r for r in rows if r["method"]==label and r["scene"]==name]
            print(name,label,np.round([np.mean([r[key] for r in g]) for key in
                  ("accepted","eligible","fresh","full","roi","large")],6))

if __name__=="__main__":
    for seed in (*train,tile_seed): acquire(seed)
    evaluate()
