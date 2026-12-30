"""CPU numerical feasibility checks for #105, #104 and #103."""
import numpy as np
from scipy.special import ndtri,ndtr


def cores(f):
    # Rank truncation of each TT unfolding, exact grid, no cross sampling.
    ranks=[1]
    for i in range(1,16):
        s=np.linalg.svd(f.reshape(2**i,-1),compute_uv=False)
        tail=np.cumsum(s[::-1]**2)
        ranks.append(len(s)-int(np.sum(tail<=tail[-1]*1.e-8)))
    return 2*np.dot(ranks,ranks[1:]+[1])


def quantics():
    x,y=np.indices((256,256))
    swap=np.arange(16).reshape(2,8).T.flatten()
    for label,f in [('band',abs(x-y)<4),('slope',3*x>2*y+56),('slit',x==y)]:
        f=f.astype(float)
        xor=f[x,y^x]
        assert np.array_equal(xor[x,y^x],f)
        print('QTT',label,*[cores(g) for g in (
            f,f.reshape([2]*16).transpose(swap),xor.reshape([2]*16).transpose(swap))])


def rotation():
    # Normal-space Givens, then normal CDF. No clipping at domain boundaries.
    z=ndtri((np.arange(128)+.5)/128)
    x,y=np.meshgrid(z,z)
    for angle in [0,np.pi/8,np.pi/4]:
        a,b=np.cos(angle),np.sin(angle)
        u,v=ndtr(a*x-b*y),ndtr(b*x+a*y)
        m,n=ndtri(u),ndtri(v)
        np.testing.assert_allclose(m*m+n*n,x*x+y*y,atol=1.e-9)
        for name,f in [('normal',np.exp(-8*(m-n)**2-.1*(m+n)**2)),
                       ('edge',np.exp(-32*(u-v)**2)*(u+.3*v>.6))]:
            s=np.linalg.svd(f,compute_uv=False)
            print('rotation',name,round(angle,3),sum(s>s[0]*1.e-5),round(f.mean(),7))


def bayes(noise):
    # Finite-grid integral. Expected reduction k(I,x)^2 / k(x,x).
    grid=(np.arange(256)+.5)/256
    K=np.exp(-.5*((grid[:,None]-grid)/.09)**2)
    cost=1.+2*(grid>.7)
    chosen=[]
    for _ in range(16):
        d=np.diag(K)+noise
        score=K.mean(axis=0)**2/d/cost
        score[chosen]=-1
        j=np.argmax(score)
        chosen.append(j)
        K-=np.outer(K[:,j],K[:,j])/d[j]
    x=grid[chosen]
    A=np.exp(-.5*((x[:,None]-x)/.09)**2)+noise*np.eye(len(x))
    B=np.exp(-.5*((x[:,None]-grid)/.09)**2)
    weights=np.linalg.solve(A,B.mean(axis=1))
    for width in [.12,.004]:
        f=np.exp(-.5*((grid[:,None]-grid)/width)**2)
        target=f.mean(axis=0)
        err=weights@f[chosen]-target
        uniform=f[8::16].mean(axis=0)-target
        print('GP',noise,width,'cost',cost[chosen].sum(),cost[8::16].sum(),
              'RMSE',np.sqrt(np.mean(err**2)),np.sqrt(np.mean(uniform**2)),
              'coverage',np.mean(abs(err)<=1.96*np.sqrt(K.mean())))


if __name__=='__main__':
    quantics()
    rotation()
    bayes(1.e-9)
    bayes(.001)
