"""Synthetic float32 check of the two strand rejection predicates.

Construct rays through the cylinder including endpoints and tangencies.
This does not model GPU traversal, contraction or native sqrt precision.
"""
import numpy as np


def unit(a):
    return a/np.linalg.norm(a,axis=1,keepdims=True)


def dot(a,b):
    return np.sum(a*b,axis=1)


def verify():
    rng=np.random.default_rng(77)
    n=200000
    axis=unit(rng.normal(size=(n,3)))
    axis[:3]=np.eye(3)
    x=unit(np.cross(axis,np.where(abs(axis[:,2:])<.8,[0.,0.,1.],[0.,1.,0.])))
    y=np.cross(axis,x)
    length=10**rng.uniform(-5,1,n)
    radius=10**rng.uniform(-7,-1,n)
    angle=rng.uniform(0,2*np.pi,(n,1))
    radial=x*np.cos(angle)+y*np.sin(angle)
    d=unit(rng.normal(size=(n,3)))
    d[:n//4]=axis[:n//4]
    d[n//2:]=np.cross(axis,radial)[n//2:]
    height=rng.uniform(size=n)
    height[::3]=0
    height[1::3]=1
    q=axis*(height*length)[:,None]+radial*radius[:,None]
    q-=d*dot(q,d)[:,None]
    axis,x,y,q,d,length,radius=(v.astype(np.float32) for v in (axis,x,y,q,d,length,radius))
    sep=np.cross(d,axis)
    norm=dot(sep,sep)
    gap=dot(q,sep)
    assert not np.any((norm>1e-8)&(gap*gap>(2.01*radius**2+1e-10*(1+dot(q,q)+length**2))*norm))
    m=np.cross(q-.5*length[:,None]*axis,d)
    pad=2e-6+2e-6*(length+np.sqrt(dot(q,q)))
    r=radius+pad
    z=.5*length+pad
    u,v,w=(abs(dot(d,b)) for b in (x,y,axis))
    guard=pad*np.max(abs(d),axis=1)
    for b,extent in ((x,r*w+z*v),(y,r*w+z*u),(axis,r*(u+v))):
        assert not np.any(abs(dot(m,b))>extent+guard)


if __name__=='__main__':
    verify()
