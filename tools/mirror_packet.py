"""Experiment W on the R channel of 3x3 tiles of 64x64 mirror samples."""
import json
from pathlib import Path
import numpy as np
folder=Path("out/reflection/clamp/sequence")

def split(x):
    a,b,c,d=[x[:,i::2,j::2] for i,j in ((0,0),(0,1),(1,0),(1,1))]
    return np.stack([a+b+c+d,a-b+c-d,a+b-c-d,a-b-c+d],axis=1)*.5

def join(v):
    a,b,c,d=v.transpose(1,0,2,3)
    n,k,_=a.shape
    x=np.empty((n,k*2,k*2))
    for (i,j),z in zip(((0,0),(0,1),(1,0),(1,1)),(a+b+c+d,a-b+c-d,a+b-c-d,a-b-c+d)):
        x[:,i::2,j::2]=z*.5
    return x

def packet(x,tau):
    n,k,_=x.shape
    keep=x*x>tau
    count=keep.sum((1,2))
    rec=np.where(keep,x,0.)
    err=((x-rec)**2).sum((1,2))
    flags=np.full(n,int(k>2))
    if k>2:
        child=packet(split(x).reshape(-1,k//2,k//2),tau)
        e,c,b=[v.reshape(n,4).sum(1) for v in child[:3]]
        better=e+c*tau<=err+count*tau
        approx=join(child[3].reshape(n,4,k//2,k//2))
        rec[better]=approx[better]
        err[better]=e[better]
        count[better]=c[better]
        flags[better]+=b[better]
    return err,count,flags,rec

def standard(x):
    if x.shape[1]==1:
        return x[:,0,0]
    v=split(x)
    return np.concatenate([standard(v[:,0]),v[:,1:].ravel()])

def evaluate(x,tau):
    e,c,b,rec=packet(x,tau)
    np.testing.assert_allclose(e,((x-rec)**2).sum((1,2)),atol=1e-10)
    coeff=standard(x)**2
    np.testing.assert_allclose(np.sum(coeff),np.sum(x*x),rtol=1e-12)
    suffix=np.r_[0,np.cumsum(np.sort(coeff))][::-1]
    k,bits=int(c.sum()),int(b.sum())
    # Dense 1-bit occupancy mask plus 32 bits per retained coefficient.
    # The standard transform is implicit. The packet additionally signals
    # one split/stop bit per visited nonterminal node.
    size=(x.size+32*k+bits+7)//8
    matched=min(x.size,(size*8-x.size)//32)
    return dict(tau=tau,kept=k,tree_bits=bits,bytes=size,matched=matched,
        error=e.sum(),standard=suffix[k],equal_bytes=suffix[matched],
        cost=e.sum()+tau*k)

if __name__=="__main__":
    rows=[]
    for t in range(44):
        with np.load(folder/f"{t:02d}.npz") as data:
            plane=data["samples"][0,...,0].astype(float)
        x=plane.reshape(3,64,3,64).transpose(0,2,1,3).reshape(9,64,64)
        for tau in (1e-2,1e-3,1e-4,1e-5):
            rows.append(dict(frame=t,**evaluate(x,tau)))
    for tau in sorted({r["tau"] for r in rows}):
        g=[r for r in rows if r["tau"]==tau]
        def avg(k): return np.mean([r[k] for r in g])
        print(tau,*(round(avg(k),5) for k in ("kept","tree_bits","bytes","error","standard","equal_bytes","cost")))
    (folder/"packet.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
