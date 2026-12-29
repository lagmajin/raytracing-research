"""Replay frame_moments.inc over independent DXR 1 spp draws at matched budget."""
from pathlib import Path
import json
import sys
import numpy as np
from studio_lens_samples import regions


def stop(paths,nas):
    total=np.zeros_like(paths[0])
    m=np.zeros(total.shape[:-1])
    counts=np.full(m.shape,12)
    quiet=np.zeros_like(m,dtype=bool)
    for i,value in enumerate(paths[:12]):
        n=i+1
        delta=value-total
        scale=np.maximum(.02,np.linalg.norm(total,axis=-1))
        tolerance=.18
        if nas and 4<=i<11:
            cv=np.sqrt(np.maximum(0,m/(i-1)))/scale
            last=np.linalg.norm(delta,axis=-1)/scale
            score=(-.09981636+.07502449*i+.48621215*np.maximum(0,1-cv)
                   +.18489065*np.maximum(0,.5-last)+.03400678*np.maximum(0,1-10*scale))
            tolerance+=.105*np.clip((score-.48)*4,0,1)*((scale>.035)&(last<.85)&(cv<.95))
        total+=delta/n
        m+=(delta*(value-total)).sum(-1)
        if n>=4:
            norm=np.linalg.norm(total,axis=-1)
            ok=m<=n*(n-1)*(tolerance*np.maximum(norm,.02))**2
            counts=np.where(ok&quiet&((norm>0)|(n>=8)),np.minimum(counts,n),counts)
            quiet=ok
    return counts


if __name__=="__main__":
    folder=Path(sys.argv[1])
    paths=np.stack([np.load(folder/f"lens{i}.npz")["crops"] for i in range(32)]).astype("d")
    truth=paths[12:].mean(0)
    prefix=np.cumsum(paths[:12],axis=0)
    for region,name in enumerate(regions):
        a=stop(paths[:,region],False)
        b=stop(paths[:,region],True)
        fill=b.copy()
        left=int(a.sum()-b.sum())
        rng=np.random.default_rng(65)
        while left:
            ids=np.flatnonzero(fill<12)
            ids=rng.permutation(ids)[:left]
            fill.flat[ids]+=1
            left-=len(ids)
        assert fill.sum()==a.sum()
        for label,count in (("local",a),("nas",b),("matched",fill)):
            y,x=np.indices(count.shape)
            image=prefix[count-1,region,y,x]/count[...,None]
            err=np.linalg.norm(image-truth[region],axis=-1)
            relative=err/np.maximum(.02,np.linalg.norm(truth[region],axis=-1))
            print(json.dumps(dict(region=name,policy=label,samples=int(count.sum()),
                rmse=float(np.sqrt((err**2).mean()/3)),early_large=int(((count<12)&(relative>.5)).sum()))))
