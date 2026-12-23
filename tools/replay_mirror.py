"""Replay actual DXR samples and correspondence fields with controlled location errors.
Timing of this Python analysis is not a GPU measurement.
"""
from pathlib import Path
import argparse,json
import numpy as np
from capture_mirror import names,N,trials,folder
from mirror_clamp_scenes import reference

methods=("fresh","fixed","length","clip3","clip1","quadratic","adaptive","residual","debiased","propagate")
def sq(a):
    return np.einsum("...i,...i->...",a,a)

class State:
    def __init__(self,method):
        self.method=method
        self.image=None
        self.prev_error=None
        self.age=np.ones(N*N,dtype=np.int16)
        self.p=np.zeros(N*N)
        if method=="adaptive":
            self.window=np.zeros((N*N,8,2,3),dtype=np.float64)

    def rolling(self,cur,hist,idx,old):
        # Carry the same eight (current,previous) pairs as the accepted color.
        # Reset rejected tracks to a single (current,current) pair.
        n=np.minimum(self.age[old]+1,8)
        w=self.window[old].copy()
        w[:,1:]=w[:,:-1].copy()
        w[:,0,0]=cur
        w[:,0,1]=hist
        keep=np.arange(8)[None,:]<n[:,None]
        d=w[:,:,0]-w[:,:,1]
        md=(d*keep[:,:,None]).sum(1)/n[:,None]
        centered=(d-md[:,None,:])*keep[:,:,None]
        # Cov(K,D) / (Var(D)+||mean D||²) with ddof=1, D=K-H.
        numer=np.einsum("ijk,ijk->i",centered,w[:,:,0])
        den=np.einsum("ijk,ijk->i",centered,centered)+(n-1)*sq(md)
        beta=np.full(len(n),.5)
        safe=(n>=4)&(den>1e-12*(n-1))
        beta[safe]=np.clip(numer[safe]/den[safe],0,1)
        self.window[idx]=w
        return beta

    def draw(self,x,v,expected,lookup,valid):
        out=x.copy()
        mask=np.zeros(N*N,bool)
        if self.image is not None and self.method!="fresh":
            use=np.flatnonzero(valid)
            gate=np.max(abs(self.image[lookup[use]]-expected[use]),axis=1)<=.6
            mask[use[gate]]=True
        idx=np.flatnonzero(mask)
        old=lookup[idx]
        updated=v.copy()
        if idx.size:
            current=x[idx]
            hist=self.image[old]
            r=sq(hist-current)
            a=v[idx]
            q=a/np.maximum(r,1e-30)
            m=self.method
            if m=="adaptive":
                beta=self.rolling(current,hist,idx,old)
            elif m=="length":
                reset=r>9*a
                age=np.where(reset,1,np.minimum(self.age[old]+1,8))
                beta=age/(age+1.)
            elif m=="fixed": beta=np.full(len(idx),.8)
            elif m=="clip3": beta=.8*np.minimum(1.,3*np.sqrt(q))
            elif m=="clip1": beta=.8*np.minimum(1.,np.sqrt(q))
            elif m=="quadratic": beta=.8*np.minimum(1.,4*q)
            elif m=="residual": beta=a/np.maximum(1e-7,1.25*a+r)
            elif m=="debiased": beta=np.minimum(.8,q)
            elif m=="propagate":
                p=self.p[old]
                beta=np.minimum(.95,a/np.maximum(1e-7,np.maximum(a+p,r)))
                updated[idx]=(1-beta)**2*a+beta**2*p
            else: raise ValueError(m)
            out[idx]+=beta[:,None]*(hist-current)
            if m!="length":
                age=np.minimum(self.age[old]+1,8)
            self.age[idx]=age
        self.age[~mask]=1
        if self.method=="adaptive":
            self.window[~mask,0,0]=x[~mask]
            self.window[~mask,0,1]=x[~mask]
        self.p=updated
        self.image=out
        return out,mask

def load():
    refs={s:reference(s).reshape(-1,3) for s in set(names)}
    series=[]
    for t,name in enumerate(names):
        with np.load(folder/f"{t:02d}.npz") as data:
            series.append((name,refs[name],data["samples"].reshape(trials,-1,4),
                data["expected"].reshape(-1,3),data["uv"].reshape(-1,2),data["k"].ravel()))
    return series

def replay(series,trial,sigma,policies=methods):
    states={m:State(m) for m in policies}
    rows=[]
    prev=None
    rng=np.random.default_rng(99000+trial)
    for t,(name,ref,samples,expected,uv,k) in enumerate(series):
        x=samples[trial,:,:3].astype(float)
        v=samples[trial,:,3].astype(float)
        coord=np.floor(uv+sigma*rng.standard_normal(uv.shape)).astype(int)
        lookup=coord[:,1]*N+coord[:,0]
        valid=(k>=0)&(coord.min(axis=1)>=1)&(coord.max(axis=1)<N-1)
        if sigma==0:
            assert np.array_equal(lookup[valid],k[valid])
        change=(prev-ref) if prev is not None else np.zeros_like(ref)
        norm=sq(change).sum()
        phase="move" if norm>0 else "hold"
        for m,state in states.items():
            out,mask=state.draw(x,v,expected,lookup,valid)
            error=out-ref
            if prev is not None:
                delta=error-state.prev_error
                rows.append(dict(frame=t,scene=name,phase=phase,method=m,trial=trial,sigma=sigma,
                    mse=np.mean(error**2),l2=np.sqrt(sq(error).sum()/sq(ref).sum()),
                    temporal=np.mean(delta**2),large=int((abs(error).max(axis=1)>.1).sum()),
                    lag=float(np.sum(error*change)/norm) if norm>0 else None,
                    admitted=int(mask.sum()),moved=int(((lookup!=k)&valid).sum())))
            state.prev_error=error
        prev=ref
    return rows

def summary(rows):
    records=[]
    for sigma in sorted({r["sigma"] for r in rows}):
        for name in sorted({r["method"] for r in rows}):
            group=[r for r in rows if r["method"]==name and r["sigma"]==sigma]
            record=dict(method=name,sigma=sigma)
            for metric in ("mse","temporal","large","admitted","l2","moved"):
                record[metric]=np.mean([r[metric] for r in group])
            for phase in ("move","hold"):
                record[phase]=np.mean([r["mse"] for r in group if r["phase"]==phase])
            record["lag"]=np.mean([abs(r["lag"]) for r in group if r["lag"] is not None])
            records.append(record)
            print(sigma,name,*np.round([record[k]*1e4 for k in ("mse","move","hold","temporal","lag")],4),flush=True)
    return records

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--pilot",action="store_true")
    args=p.parse_args()
    series=load()
    rows=[]
    for trial in range(2 if args.pilot else trials):
        for sigma in (0.,.3,1.):
            rows.extend(replay(series,trial,sigma))
        print(trial,flush=True)
    result=summary(rows)
    if not args.pilot:
        (folder/"summary.json").write_text(json.dumps(result,indent=1,allow_nan=False)+"\n")
        (folder/"replay.json").write_text(json.dumps(rows,allow_nan=False)+"\n")
