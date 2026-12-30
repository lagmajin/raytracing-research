"""CPU estimator checks. Evaluate all outcomes for exact discrete moments."""
import numpy as np


def noise():
    rng=np.random.default_rng(42)
    xy=rng.random((65536,2))*8
    grid=rng.standard_normal((256,256))
    def value(x):
        i=np.floor(x).astype(int)
        f=x-i
        u,v=(f*f*(3-2*f)).T
        a,b=i.T
        def g(i,j):
            return grid[(a+i)%256,(b+j)%256]
        return (1-u)*((1-v)*g(0,0)+v*g(0,1))+u*((1-v)*g(1,0)+v*g(1,1))
    terms=np.array([value(xy*(2**j)) for j in range(8)])
    w=.5**np.arange(8)
    w/=w.sum()
    exact=w@terms
    for fixed in (0,2,4):
        prob=w[fixed:]/w[fixed:].sum()
        estimate=w[:fixed]@terms[:fixed]+terms[fixed:]*w[fixed:].sum()
        assert np.allclose(prob@estimate,exact)
        variance=prob@((estimate-exact)**2)
        print('octaves, RMS, squared-output bias',fixed+1,np.sqrt(variance.mean()),
              (prob@(estimate**2)-exact**2).mean())


def product():
    # One-dimensional slice: tabulate a light proposal, then fit a second
    # warp in its uniform coordinates to the material term.
    x=(np.arange(4096)+.5)/4096
    light=.01+np.exp(-((x-.35)/.15)**2)
    q=light/light.sum()
    u=np.cumsum(q)-q/2
    cell=(u*32).astype(int)
    for center in (.4,.7):
        bsdf=.02+np.exp(-((x-center)/.06)**2)
        f=light*bsdf
        fit=np.bincount(cell,q*bsdf)/np.bincount(cell,q)
        p=q*fit[cell]
        p/=p.sum()
        for mask in (1.,x<.28):
            value=f*mask
            def rv(pdf):
                return ((value**2/pdf).sum()/value.sum()**2)-1
            print('center, unoccluded, relative variance before/after',center,np.isscalar(mask),rv(q),rv(p))


if __name__=='__main__':
    noise()
    product()
