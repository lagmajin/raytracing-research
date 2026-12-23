"""Search fixed periodic offsets against eight normals. Integer coordinates."""
import itertools
import numpy as np
from mirror_phase_bound import bound

directions=[(1,0),(0,1),(1,1),(1,-1),(2,1),(2,-1),(1,2),(1,-2)]

def gaps(p,square):
    a,b,c,d=p
    x,y=np.mgrid[-4:5,-4:5].reshape(2,-1)
    if not square:
        mask=np.minimum(abs(x),abs(y))<=1
        x,y=x[mask],y[mask]
    i,j=np.mgrid[:8,:8].reshape(2,-1,1)
    u=32*x+4*((a*(i+x)+b*(j+y))%8)
    v=32*y+4*((c*(i+x)+d*(j+y))%8)
    out=[]
    for r,s in directions:
        lo=32*min(0,s)
        hi=32*(r+max(0,s))
        z=u*r+v*s
        values=np.sort(np.concatenate([z+(r+s),z+3*(r+s)],axis=1))
        keep=(values[:,1:]>lo)&(values[:,:-1]<hi)
        out.append(int(np.where(keep,np.diff(values,axis=1),0).max()))
    return out

def score(g):
    return max(v*v*10//(x*x+y*y) for v,(x,y) in zip(g,directions)),sum(g)

if __name__=="__main__":
    for square in (False,True):
        results=[]
        for p in itertools.product(range(8),range(1,8,2),range(1,8,2),range(8)):
            g=gaps(p,square)
            results.append((score(g),p,g))
        _,best,expected=min(results)
        assert expected==[bound(best,n,square=square) for n in directions]
        print(square,*sorted(results)[:3],flush=True)
