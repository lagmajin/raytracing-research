"""Independent quadrature checks for the isotropic spherical cap sampler."""
import numpy as np


def furnace(nv, alpha, bounded, n=512):
    # Stretched incident direction, unnormalized half vector reconstruction.
    sine = np.sqrt(1 - nv**2)
    length = np.hypot(nv, alpha*sine)
    c = nv/length
    k = min(1., (1-alpha**2)*(1+sine)/(1+sine+alpha**2*(1-sine))+1e-6) if bounded else 1.
    u = (np.arange(n)+.5)/n
    z = (1-u*(1+k*c))[:, None]
    radial = np.sqrt(1-z*z)
    phi = 2*np.pi*u
    hx = alpha*(alpha*sine/length + radial*np.cos(phi))
    hy = alpha*radial*np.sin(phi)
    hz = c+z
    nl = 2*hz*(hx*sine+hz*nv)/(hx*hx+hy*hy+hz*hz)-nv
    nl = np.maximum(0., nl)
    compensation = (1+k*c)/(1+c)
    gain = compensation*2*nl/(nl+np.sqrt(alpha**2+(1-alpha**2)*nl**2))
    return gain.mean(), (nl == 0).mean()


def check():
    worst = 0.
    for alpha in (.025,.1,.25,.5,.8,1.):
        for nv in (.02,.1,.5,.9,1.):
            base, rejected = furnace(nv,alpha,False)
            updated, clipped = furnace(nv,alpha,True)
            worst = max(worst,abs(updated-base))
            assert clipped <= rejected+.0001, (nv,alpha,rejected,clipped)
            assert abs(updated-base)<.001, (nv,alpha,base,updated)
            if nv==1:
                assert clipped==0
                assert abs(rejected-alpha**2/(1+alpha**2)) < .001
    print("30 cases, worst absolute furnace difference",worst)


if __name__=="__main__":
    check()
