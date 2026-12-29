"""Conditional per-light variance at held-out receivers using Junkshop .wfl."""
import json
import sys
from time import perf_counter
import numpy as np

def compute(lights,points,normals):
    delta=lights[None,:,:3]-points[:,None]
    dist2=np.maximum((delta*delta).sum(2),1e-8)
    wi=delta/np.sqrt(dist2[:,:,None])
    cross=np.cross(lights[:,4:7],lights[:,8:11])
    area=np.linalg.norm(cross,axis=1)
    flux=lights[:,12:15]@np.array([.25,.55,.20])*np.where(lights[:,3]>0,1,area)
    values=np.maximum(0,(wi*normals[:,None]).sum(2))*flux/(dist2+lights[:,15]**2)
    facing=-(wi*cross).sum(2)/np.maximum(area,1e-9)
    values*=np.where(lights[:,3]>0,1,np.maximum(facing,0))
    prob=np.zeros_like(values)
    def score(ids):
        center=lights[ids,:3].mean(0)
        r2=max(((lights[ids,:3]-center)**2).sum(1).max(),(.25*area[ids]+lights[ids,15]**2).max())
        v=center-points
        d2=np.maximum((v*v).sum(1),1e-8)
        front=np.maximum(.04,facing[:,ids[0]]) if len(ids)==1 and area[ids[0]] else 1.
        cosine=np.maximum(.05 if len(ids)==1 else .35,(v*normals).sum(1)/np.sqrt(d2))
        return np.maximum(1e-8,flux[ids]).sum()*front*cosine/(d2+r2)
    def visit(ids,mass,depth):
        if len(ids)==1:
            prob[:,ids[0]]=mass
            return
        spread=np.ptp(lights[ids,:3],axis=0)
        axis=spread.argmax()
        ids=ids[np.argsort(lights[ids,axis],kind="stable")]
        gap=np.diff(lights[ids,axis])
        k=gap.argmax()+1 if depth<3 and len(ids)>=5 and gap.max()>.4*spread.max() else len(ids)//2
        a,b=score(ids[:k]),score(ids[k:])
        p=np.clip(a/(a+b),.025,.975)
        visit(ids[:k],mass*p,depth+1)
        visit(ids[k:],mass*(1-p),depth+1)
    visit(np.arange(len(lights)),1.,0)
    return prob,values


if __name__=="__main__":
    lights=np.loadtxt(sys.argv[1],skiprows=1)
    assert lights.shape==(17,16)
    rng=np.random.default_rng(460)
    p=rng.uniform([-2,-2,0],[3,2,3],(8192,3))
    n=rng.normal(size=p.shape)
    n/=np.linalg.norm(n,axis=1,keepdims=True)
    features=np.c_[p,n,np.ones(len(n))]
    weights=rng.normal(size=(7,48))
    def train(l):
        _,val=compute(l,p[:4096],n[:4096])
        h=np.maximum(features[:4096]@weights,0)
        return np.linalg.solve(h.T@h+np.eye(48)*.1,h.T@np.log1p(val))
    for change in (False,True):
        if change:
            lights[0,12:15]=0
            lights[2,12:15]*=8
        t=perf_counter()
        fit=train(lights)
        fit_ms=(perf_counter()-t)*1000
        if not change:
            old=fit
        q,v=compute(lights,p[4096:],n[4096:])
        for name,w in (("tree",None),("fit",fit),("stale",old)):
            if name=="stale" and not change:
                continue
            mix=q
            if w is not None:
                pred=np.maximum(1e-7,np.expm1(np.maximum(features[4096:]@weights,0)@w))
                mix=.5*q+.5*pred/pred.sum(1,keepdims=True)
            assert mix.min()>0 and np.allclose(mix.sum(1),1)
            var=(v*v/mix).sum(1)-v.sum(1)**2
            print(json.dumps(dict(change=change,mode=name,variance=float(var.mean()),
                min_probability=float(mix.min()),p99=float(np.quantile(var,.99)),
                fit_ms=fit_ms if name=="fit" else 0)))
