"""Numerical checks for finite, nonnegative densities and finite segment culling."""
import numpy as np

rng = np.random.default_rng(130)
a,b = np.exp2(rng.uniform(-48,48,(2,100000))).astype(np.float32)
a[:100]=0
b[-100:]=0

def weight(a,b,k):
    scale=np.maximum(a,b)
    x,y=a/scale,b/scale
    return (1-k)*x*x/(x*x+y*y)+k*x/(x+y)

for j in range(257):
    total=weight(a,b,j/256)+weight(b,a,j/256)
    assert np.max(abs(total-1))<4e-7

# Construct segments that pass through a triangle. Rejecting any would
# invalidate the enclosing-sphere lower bound for these float32 samples.
for scale in [0.001,1,1000]:
    u,v,start=(rng.normal(size=(3,50000,3))*scale).astype(np.float32)
    w=rng.dirichlet([1,1,1],size=len(u)).astype(np.float32)
    point=u*w[:,0:1]+v*w[:,1:2]
    fraction=rng.uniform(.01,.99,(len(u),1)).astype(np.float32)
    half=(point-start)*.5/fraction
    center=start+half
    gap=np.maximum(0,np.maximum(np.minimum(0,np.minimum(u,v))-center,
                                center-np.maximum(0,np.maximum(u,v))))
    assert np.all((gap*gap).sum(1)<=(half*half).sum(1)*1.0001+1e-8)
print('257 MIS coefficients and 150000 constructed segment hits passed')
