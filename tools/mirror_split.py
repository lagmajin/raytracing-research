"""Port the budget-5 spatial/temporal split to moving DXR correspondences.

The shared weights are fitted across tracks, with independent training/test
seeds. Center within each pixel and channel, never across scene content.
"""
import json
import numpy as np
from replay_mirror import load,folder,N

def fit(x,y,center):
    # x: seed, pixel, channel, estimator. Unit sum via contrasts versus K.
    a=x-x.mean(axis=0,keepdims=True) if center else x-y[None,:,:,None]
    a=a.reshape(-1,x.shape[-1])
    d=a[:,1:]-a[:,0:1]
    v=np.linalg.lstsq(d.T@d,-d.T@a[:,0],rcond=1e-10)[0]
    return np.r_[1-v.sum(),v]

def evaluate(x,y):
    for policy in ("cov","risk","equal","fresh"):
        if policy=="fresh":
            w=np.eye(1,x.shape[-1])[0]
        elif policy=="equal":
            w=np.ones(x.shape[-1])/x.shape[-1]
        else:
            w=fit(x[:8],y,policy=="cov")
        assert abs(w.sum()-1)<1e-9
        error=np.einsum("spce,e->spc",x,w)-y
        mse=(error**2).mean(axis=(1,2))
        yield dict(policy=policy,w=w.tolist(),train=mse[:8].mean(),test=mse[8:].tolist())

def experiment(series):
    offsets=np.array([-1,1,-N,N,N+1])
    rows=[]
    for t in range(5,len(series)):
        name,ref,samples,*_=series[t]
        loc=np.arange(N*N)
        valid=np.ones(N*N,bool)
        path=[]
        for step in range(5):
            loc=series[t-step][-1][loc]
            valid&=loc>=0
            loc=np.maximum(loc,0)
            path.append(loc)
        valid=valid.reshape(N,N)
        valid[[0,-1]]=False
        valid[:,[0,-1]]=False
        ids=np.flatnonzero(valid)
        if len(ids)==0:
            continue
        past=np.stack([series[t-i-1][2][:,k[ids],:3] for i,k in enumerate(path)])
        k=samples[:,ids,:3]
        spatial=[samples[:,ids+off,:3] for off in offsets]
        stationary=all(series[t-i][0]==name for i in range(1,6))
        for nt in (0,2,5):
            cols=[k]+([past[:nt].mean(0,dtype=float)] if nt else [])+spatial[:5-nt]
            x=np.stack(cols,axis=-1).astype(float)
            for r in evaluate(x,ref[ids]):
                rows.append(dict(frame=t,scene=name,stationary=stationary,pixels=len(ids),nt=nt,**r))
    return rows

def summarize(rows):
    for policy in ("fresh","equal","cov","risk"):
        for nt in (0,2,5):
            part=[r for r in rows if r["policy"]==policy and r["nt"]==nt]
            w=[r["pixels"] for r in part]
            test=np.average([r["test"] for r in part],axis=0,weights=w)
            train=np.average([r["train"] for r in part],weights=w)
            print(policy,nt,len(part),sum(w),np.round([train*1e4,test.mean()*1e4,test.min()*1e4,test.max()*1e4],4))

if __name__=="__main__":
    series=load()
    for name in ("moving","static"):
        data=series
        if name=="static":
            # Independent captures of the same pose. Identity lookup on the
            # geometrically valid interior, avoiding motion rounding here.
            data=[(v[0],v[1],v[2],v[3],v[4],np.where(v[-1]>=0,np.arange(N*N),-1))
                  for v in [series[i] for i in (1,2,3,9,10,11,41,42,43)]]
            assert all(v[0]=="base" for v in data)
        rows=experiment(data)
        summarize(rows)
        (folder/("split-"+name+".json")).write_text(json.dumps(rows,allow_nan=False)+"\n")
