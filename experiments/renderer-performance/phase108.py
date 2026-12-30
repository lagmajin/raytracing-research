"""Small deterministic phase-space counterexamples for #108, #107 and #106."""
import numpy as np


def ranks(a):
    # Numerical ranks of the TT unfoldings, relative Frobenius loss <= 1e-3 each.
    result=[]
    for k in range(1,a.ndim):
        sv=np.linalg.svd(a.reshape(np.prod(a.shape[:k]),-1),compute_uv=False)
        tail=np.cumsum(sv[::-1]**2)
        result.append(len(sv)-int(np.sum(tail<=1e-6*tail[-1])))
    return result


def radiance(u,v):
    return 1+np.sin(0.39*u*v)


# Fixed branch. Unfold parallel mirrors, then replace one unit of air by
# a plane-parallel glass slab. Tangential optical momentum is invariant.
x,y,p,q=np.meshgrid(np.arange(-6,6),np.arange(-6,6),np.arange(-3,4),np.arange(-3,4),indexing='ij')
px,py=p*.09,q*.09
for distance in [1,2,4]:
    for index in [1.,1.5]:
        z=np.sqrt(1-px*px-py*py)
        glass=np.sqrt(index*index-px*px-py*py)
        scale=(distance-1)/z+1/glass
        u=x+px*scale
        v=y+py*scale
        if index==1:
            np.testing.assert_allclose(u,x+distance*px/z,atol=1e-12)
        np.testing.assert_allclose(index*np.sin(np.arctan2(np.hypot(px,py),glass)),np.hypot(px,py))
        print('flow',distance,index,ranks(u),ranks(v),ranks(radiance(u,v)))

# Integer paraxial shear U=x+p, V=y+q at unit depth. Embed into a larger
# support and carry the aperture explicitly. No clamping or wrapping.
for edge in [False,True]:
    L=radiance(x+p,y+q)
    if edge:
        L=np.where(x<0,L,radiance(x+2*p,y+2*q))
    shifted=np.zeros((18,18,7,7))
    ix=(x+p+9,y+q+9,p+3,q+3)
    shifted[ix]=L
    assert np.array_equal(shifted[ix],L)
    np.testing.assert_allclose(shifted.sum(),L.sum())
    print('shear',edge,ranks(L),ranks(shifted))

# Cell probabilities for a narrow, partly occluded square light. Fit the
# square root at cell centers, validate against independent subcell samples.
N=64
x,y=np.meshgrid(np.arange(N),np.arange(N),indexing='ij')
def source(a,b):
    return .002+np.exp(-120*(a-b)**2)*(a+b>.94)

u,s,v=np.linalg.svd(np.sqrt(source((x+.5)/N,(y+.5)/N)),full_matrices=False)
guide=((u[:,:4]*s[:4])@v[:4])**2
joint=.95*guide/guide.sum()+.05/N**2
rng=np.random.default_rng(109)
test=source((x+rng.random(x.shape))/N,(y+rng.random(y.shape))/N)
for name,density in [('uniform',np.ones_like(joint)/N**2),
                     ('marginal',np.outer(joint.sum(1),joint.sum(0))),('conditional',joint)]:
    weights=test/(N*N*density)
    np.testing.assert_allclose((weights*density).sum(),test.mean())
    a,b=rng.random((2,100000))
    marginal=density.sum(axis=1)
    row=np.searchsorted(np.cumsum(marginal),a)
    cdf=np.cumsum(density/marginal[:,None],axis=1)
    col=(cdf[row]<b[:,None]).sum(axis=1)
    sample=weights[row,col]
    var=np.sum(density*(weights-test.mean())**2)
    assert abs(sample.mean()-test.mean())<6*np.sqrt(var/len(sample))
    print(name,'variance',var,'weight max',weights.max(),'ranks',ranks(density),ranks(weights))
