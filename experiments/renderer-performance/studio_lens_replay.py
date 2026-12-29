"""Finite-population lens importance and independent residual control.
Each of twelve equal strata (ordered by aperture radius squared) contains two paths.
No target RGB enters the proposal or CV network training.
"""
import json
from pathlib import Path
import sys
import numpy as np
from studio_lens_samples import regions


def random_pair(seed):
    def step(s):
        s=s*np.uint32(1664525)+np.uint32(1013904223)
        x=(s^(s>>16))*np.uint32(0x7feb352d)
        x=(x^(x>>15))*np.uint32(0x846ca68b)
        return s,((x^(x>>16))>>8)/16777216.
    s,x=step(seed)
    return x,step(s)[1]


def coords(ids,seeds):
    seed=ids[:,None]^(seeds[None,:]^np.uint32(42))
    x,y=random_pair(seed)
    r,s=random_pair(seed^np.uint32(0x69e224af))
    return np.stack((x-.5,y-.5,np.sqrt(r)*np.cos(2*np.pi*s),np.sqrt(r)*np.sin(2*np.pi*s)),axis=-1),r


def audit(rgb,ids,seeds):
    # Ridge-fit a random-feature ReLU network separately for each pixel.
    features,radius=coords(ids,seeds)
    weights=np.random.default_rng(21).normal(size=(4,8))
    hidden=np.maximum(features@weights,0.)
    x=np.concatenate((np.ones_like(hidden[:,:,:1]),hidden),axis=-1)
    train=x[:,:8]
    xt=train.transpose(0,2,1)
    model=np.linalg.solve(xt@train+np.eye(9)*.75,xt@rgb[:,:8])
    order=np.argsort(radius[:,8:],axis=1)
    def pairs(v):
        sorted_values=np.take_along_axis(v,order[:,:,None],axis=1)
        return sorted_values.reshape(len(v),12,2,3)
    prediction=pairs(np.maximum(x[:,8:]@model,0.))
    target=pairs(rgb[:,8:])
    result={}
    # Each draw estimates a pair mean. Enumerate both outcomes to measure
    # expectation and independent-stratum variance without Monte Carlo noise.
    for name in ("uniform","importance","control","both"):
        p=np.full(target.shape[:-1]+(1,),.5)
        if name in ("importance","both"):
            energy=np.linalg.norm(prediction,axis=-1,keepdims=True)+1e-5
            p=.1+.8*energy/energy.sum(axis=2,keepdims=True)
        pred=prediction if name in ("control","both") else np.zeros_like(target)
        sample=pred.mean(2,keepdims=True)+(target-pred)/(2*p)
        expectation=(p*sample).sum(2,keepdims=True)
        variance=(p*(sample-expectation)**2).sum(2).sum(1)/144
        result[name]=dict(variance=float(variance.mean()),
            worst_weight=float(.5/p.min()),max_error=float(abs(sample-target.mean(2,keepdims=True)).max()),
            probability_error=float(abs(p.sum(2)-1).max()),
            max_bias=float(abs(expectation-target.mean(2,keepdims=True)).max()))
    return result


if __name__=="__main__":
    samples=[]
    seeds=[]
    for i in range(32):
        with np.load(Path(sys.argv[1])/f"lens{i}.npz") as f:
            samples.append(f["crops"])
            seeds.append(f["seed"].item())
    assert len(set(seeds))==32
    for k,(name,(x,y)) in enumerate(regions.items()):
        ids=np.arange(128,dtype="uint32")[None,:]+x+1920*(y+np.arange(128,dtype="uint32")[:,None])
        rgb=np.stack([v[k].reshape(-1,3) for v in samples],axis=1).astype("d")
        print(json.dumps(dict(region=name,results=audit(rgb,ids.ravel(),np.array(seeds,dtype="uint32"))),allow_nan=False))
