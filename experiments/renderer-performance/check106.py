"""Numerical checks for the #106 shader algebra, independent of GPU timings."""
import numpy as np

rng=np.random.default_rng(106)
N=131072
u,v=rng.random((2,N)).astype('f')
p=rng.uniform(-4,4,(N,3)).astype('f')
a=np.array([-.75145,.87315,-3.1173],'f')
x=np.array([1.623528,0,0],'f')
y=np.array([0,2.20128,1.181678e-7],'f')
normal=np.cross(x,y)


def inverse(r,a,b):
    return r*(a+b)/(a+np.sqrt(np.maximum(0,a*a+r*(b*b-a*a))))


def cdf(t,a,b):
    return t*(2*a+t*(b-a))/(a+b)


for mode in (1,2,3):
    d=a-p
    k=np.stack([1/np.maximum(1e-6,(w*w).sum(1)) for w in [d,d+x,d+y,d+x+y]])
    if mode==3:
        k=k*k
    k=k*(3.2/k.sum(0))+.2
    def h(t):
        return (1-t)*k[[0,2]]+t*k[[1,3]]
    def density(s,t):
        i,j=h(s)
        return (i+j)*.5 if mode==1 else i*(1-t)+j*t
    i,j=k[0]+k[2],k[1]+k[3]
    s=inverse(u,i,j)
    t=inverse(v,*h(s)) if mode!=1 else v
    err=max(abs(cdf(s,i,j)-u).max(),abs(cdf(t,*h(s))-v).max() if mode!=1 else 0)
    local=(a+s[:,None]*x+t[:,None]*y)-a
    det=normal@normal
    ss=(np.cross(local,y)@normal)/det
    tt=(np.cross(x,local)@normal)/det
    pdf=density(s,t)
    diff=abs(pdf-density(ss,tt)).max()
    mean=(1/pdf).mean()
    assert err<2e-6 and diff<3e-6 and pdf.min()>.199 and abs(mean-1)<.005
    print(mode,'cdf',err,'reverse',diff,'constant integral',mean)
