"""CUDA microbenchmarks, not renderer frame timings. Requires CuPy, NumPy."""
import cupy as cp
import numpy as np


def timed(f,n=30):
    f()
    a,b=cp.cuda.Event(),cp.cuda.Event()
    a.record()
    for _ in range(n):
        result=f()
    b.record()
    b.synchronize()
    return result,cp.cuda.get_elapsed_time(a,b)/n


def scatter():
    # Uniform open longitude arc at fixed latitude. Zero-pad to avoid wrap.
    for n in (128,1024):
        g=0.8
        x=cp.arange(n,dtype=cp.float64)
        k=(1-g*g)/(4*np.pi*(1+g*g-2*g*cp.cos(np.pi*x/n))**1.5)
        t=k[cp.abs(cp.arange(n)[:,None]-cp.arange(n))]
        signal=cp.random.random((128,n))
        fft=cp.fft.rfft(cp.concatenate((k,cp.zeros(1),k[:0:-1])))
        reference,td=timed(lambda: signal@t)
        test,tf=timed(lambda: cp.fft.irfft(cp.fft.rfft(signal,n=2*n)*fft)[:,:n])
        print('arc',n,'dense/FFT ms',td,tf,'max',float(cp.max(cp.abs(test-reference))))
    # HG is zonal. Integrate each Legendre eigenvalue by independent quadrature.
    mu,w=np.polynomial.legendre.leggauss(256)
    p=np.polynomial.legendre.legvander(mu,63)
    for g in (0.5,0.95):
        values=(w*(1-g*g)/(2*(1+g*g-2*g*mu)**1.5))@p
        degrees=cp.arange(64)
        diagonal=cp.repeat(g**degrees,2*degrees+1)
        coeff=cp.random.random((512,4096))
        _,ms=timed(lambda: coeff*diagonal)
        print('SH',g,'eigenvalue error',np.max(abs(values-g**np.arange(64))),
              'L=15 tail operator norm',g**16,'GPU multiply ms',ms)


def extinction():
    # sigma(x,t) = 2 + x + 0.2 sin(2pi*t) on [0,1].
    # Rank-one control c(x) times 1(t); Poisson product allows signed residual.
    n=1<<19
    x=cp.arange(n,dtype=cp.float64)%256/256
    truth=cp.exp(-2-x)
    for control in (False,True):
        def simulate():
            rate=0.2 if control else 3.2
            counts=cp.random.poisson(rate,size=n)
            indices=cp.repeat(cp.arange(n),counts)
            residual=.2*cp.sin(2*np.pi*cp.random.random(indices.size))
            if not control:
                residual+=2+x[indices]
            # Product via segmented sum of log. Zero counts give exp(0).
            sums=cp.bincount(indices,weights=cp.log1p(-residual/rate),minlength=n)
            return cp.exp(sums-2-x if control else sums),indices.size
        (v,c),ms=timed(simulate,12)
        delta=v-truth
        print('control',control,'samples',c,'ms',ms,'bias',float(delta.mean()),
              'MSE',float(cp.mean(delta**2)),'variance*ms',float(delta.var())*ms)


if __name__=='__main__':
    cp.random.seed(42)
    scatter()
    extinction()
