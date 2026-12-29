"""Controlled single-scatter and time-series probes. CUDA via CuPy."""
import json
import cupy as cp
import numpy as np


def bench(fn):
    start,end=cp.cuda.Event(),cp.cuda.Event()
    times=[]
    for i in range(14):
        start.record()
        out=fn()
        end.record()
        end.synchronize()
        if i>=4:
            times.append(cp.cuda.get_elapsed_time(start,end))
    return out,times


def field(t):
    y,x,z=np.mgrid[:64,:64,:64]/63
    r=(x-.5-.12*np.sin(2*np.pi*t))**2+(y-.5)**2+(z-.5-.1*np.cos(2*np.pi*t))**2
    return np.maximum(0,1-r/.11)**2*12


def march():
    sigma=cp.asarray(field(0),dtype="f").reshape(-1,64)
    # Unit segment, normalized isotropic source changing with depth.
    source=cp.linspace(.05,1.,64,dtype="f")
    active=cp.nonzero(cp.max(sigma,axis=1)>0)[0]
    def integrate(q):
        trans=cp.exp(-cp.cumsum(q/64,axis=1))
        light=((cp.concatenate((cp.ones_like(trans[:,:1]),trans[:,:-1]),axis=1)-trans)*source).sum(1)
        return cp.stack((trans[:,-1],light),axis=1)
    def skip():
        dst=cp.zeros((4096,2),dtype="f")
        dst[:,0]=1
        dst[active]=integrate(sigma[active])
        return dst
    truth,full=bench(lambda:integrate(sigma))
    exact,empty=bench(skip)
    assert cp.allclose(exact,truth)
    xy=cp.indices((64,64),dtype="f").reshape(2,-1).T/63
    # Projection fixed before the interleaved holdout.
    w=cp.asarray(np.random.default_rng(9).normal(size=(3,64)),dtype="f")
    def hidden():
        return cp.maximum(xy@w[:2]+w[2]*.5,0)
    train=cp.arange(4096)%3!=0
    h=hidden()[train].astype("d")
    coef=cp.linalg.solve(h.T@h+cp.eye(64)*.001,h.T@truth[train]).astype("f")
    pred,network=bench(lambda:cp.clip(hidden()@coef,0,1))
    diff=pred[~train]-truth[~train]
    print(json.dumps(dict(test="march",active=int(active.size),full_ms=full,skip_ms=empty,
                          neural_ms=network,rmse=cp.sqrt((diff**2).mean(0)).get().tolist(),
                          max_abs=cp.abs(diff).max(0).get().tolist())))


def compress():
    # A learned ReLU temporal decoder. Four FP16 latent coefficients per voxel.
    t=np.arange(16)/16
    frames=np.stack([field(i).ravel() for i in t],axis=1)
    knots=np.maximum(0,t[:,None]-t[None,:])
    basis=np.c_[np.ones(16),knots]
    rng=np.random.default_rng(70)
    train=frames[rng.choice(len(frames),8192,replace=False)]
    _,_,v=np.linalg.svd(train,full_matrices=False)
    decoder=np.linalg.lstsq(basis,v[:4].T,rcond=None)[0]
    lookup=cp.asarray((basis@decoder).astype("f"))
    codes=cp.asarray(frames@v[:4].T,dtype="e")
    fp16=cp.asarray(frames,dtype="e")
    ids=cp.asarray(rng.integers(len(frames),size=1<<18,dtype="i"))
    ts=cp.asarray(rng.integers(16,size=1<<18,dtype="i"))
    ref=frames[ids.get(),ts.get()]
    for mode in ("half","latent"):
        if mode=="half":
            x,times=bench(lambda:fp16[ids,ts].astype("f"))
        else:
            x,times=bench(lambda:cp.maximum(0,(codes[ids].astype("f")*lookup[ts]).sum(1)))
        print(json.dumps(dict(test=mode,random_ms=times,rmse=float(np.sqrt(((ref-x.get())**2).mean())),
                              size=fp16.nbytes if mode=="half" else codes.nbytes+lookup.nbytes)))


if __name__=="__main__":
    march()
    compress()
