"""Deterministic scalar recurrence vs vectorized moving-window policy."""
import numpy as np
import replay_mirror as replay

def scalar(window):
    if len(window)<4:
        return .5
    x,h=np.stack(window).transpose(1,0,2)
    vx=x.var(axis=0,ddof=1).sum()
    vh=h.var(axis=0,ddof=1).sum()
    c=sum(np.cov(a,b)[0,1] for a,b in zip(x.T,h.T))
    bias=np.sum((x.mean(0)-h.mean(0))**2)
    d=vx+vh-2*c+bias
    return np.clip((vx-c)/d,0,1) if d>1e-12 else .5

def verify():
    replay.N=5
    rng=np.random.default_rng(72)
    state=replay.State("adaptive")
    pixels=replay.N**2
    prev=None
    ref=None
    for t in range(50):
        x=rng.uniform(0,.4,(pixels,3))
        expected=np.zeros_like(x)
        expected[2]=3
        # Repeated indices, occlusion, and tracks longer than the window.
        lookup=rng.integers(pixels,size=pixels)
        lookup[:2]=0
        valid=rng.random(pixels)>.1
        valid[:3]=True
        out,mask=state.draw(x,np.ones(pixels),expected,lookup,valid)
        result=x.copy()
        windows=[]
        for i,j in enumerate(lookup):
            accepted=t>0 and valid[i] and i!=2
            assert accepted==mask[i]
            if accepted:
                pairs=(prev[j]+[(x[i],ref[j])])[-8:]
                beta=scalar(pairs)
                result[i]=(1-beta)*x[i]+beta*ref[j]
            else:
                pairs=[(x[i],x[i])]
            windows.append(pairs)
        np.testing.assert_allclose(out,result,atol=1e-12,rtol=1e-12)
        prev,ref=windows,result
    print("50-frame scalar recurrence matches 1250 moving-window RGB updates")

if __name__=="__main__":
    verify()
