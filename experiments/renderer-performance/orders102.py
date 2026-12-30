"""Read the ordered C++ slab tree and compare TT unfolding storage proxies."""
import sys
import numpy as np
from scipy.special import eval_legendre


def entries(a):
    ranks=[1]
    for i in range(1,8):
        s=np.linalg.svd(a.reshape(4**i,-1),compute_uv=False)
        ranks.append(len(s)-int(np.sum(np.cumsum(s[::-1]**2)<=1e-6*(s@s))))
    return int(4*np.dot(ranks,ranks[1:]+[1]))


tree=np.fromfile(sys.argv[1],dtype=np.float64).reshape(2,-1)
mu,w=np.polynomial.legendre.leggauss(256)
for g,data in zip([.3,.9],tree):
    phase=(1-g*g)/(2*(1+g*g-2*g*mu)**1.5)
    for l in range(5):
        moment=w@(phase*eval_legendre(l,mu))
        for n in range(1,9):
            assert abs(moment**n-g**(l*n))<1e-9
    values=np.empty((8,4**8))
    def visit(depth,index,start):
        stride=(4**(8-depth)-1)//3
        width=4**(7-depth)
        for k in range(4):
            i=index+k*stride
            j=start+k*width
            values[depth,j:j+width]=data[i]
            if depth<7:
                visit(depth+1,i+1,j)
    visit(0,0,0)
    total=values.sum(0)
    assert np.all((total>=0)&(total<=1+1e-12))
    print('slab',g,entries(total),sum(map(entries,values)),total.mean(),values[-1].mean())

# Independent analog walk including a uniform azimuth. Escape after each
# collision is recorded once. Exclude the unscattered term as in the tree.
for g in [.3,.9]:
    rng=np.random.default_rng(102)
    n=200000
    mu=np.ones(n)
    z=np.zeros(n)
    sums=np.zeros(n)
    ids=np.arange(n)
    tail=0.
    for order in range(129):
        z+=mu*rng.exponential(size=n)
        escaped=(z>=1)|(z<=0)
        if 1<=order<=8:
            sums[ids[escaped]]=.9**order
        elif order>8:
            tail+=escaped.sum()*.9**order/200000
        ids=ids[~escaped]
        z=z[~escaped]
        mu=mu[~escaped]
        n=len(z)
        if not n:
            break
        u=rng.random(n)
        c=(1+g*g-((1-g*g)/(1-g+2*g*u))**2)/(2*g)
        mu=mu*c+np.sqrt(np.maximum(0,(1-mu*mu)*(1-c*c)))*np.cos(2*np.pi*rng.random(n))
    print('MC',g,sums.mean(),sums.std()/np.sqrt(len(sums)),tail,n)

# #101 independent scrambled Sobol and tensor midpoint controls.
from scipy.stats import qmc
from math import erf
for narrow in [False,True]:
    ref=.006 if narrow else 1.5*np.sqrt(np.pi)*erf(5)/10
    def estimate(points):
        x,y=points.T
        f=((x>.341)&(x<.345)) if narrow else np.exp(-100*(x-.5)**2)
        return np.mean(f*(1+y))
    grid=np.stack(np.meshgrid(*[(np.arange(8)+.5)/8]*2),axis=-1).reshape(-1,2)
    errors=[estimate(qmc.Sobol(2,scramble=True,seed=k).random_base2(6))-ref for k in range(32)]
    print('grid64',narrow,'midpoint abs',abs(estimate(grid)-ref),
          'Sobol RMSE',np.sqrt(np.mean(np.square(errors))))
