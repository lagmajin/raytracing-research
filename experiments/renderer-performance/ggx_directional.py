"""Audit the correlated GGX fit using independent visible-normal quadrature."""
import numpy as np


def integrate(a,mu,n):
    """Midpoint quadrature on a spherical cap in stretched view space.

    Returns the unescaped fraction for unit Fresnel and the integral
    of the Schlick tail, both before multiscattering compensation.
    """
    u=(np.arange(n)+.5)/n
    s=np.sqrt(1-mu*mu)
    norm=np.hypot(a*s,mu)
    z=1-u[:,None]*(1+mu/norm)
    r=np.sqrt(1-z*z)
    x=a*(a*s/norm+r*np.cos(2*np.pi*u))
    y=a*r*np.sin(2*np.pi*u)
    h=mu/norm+z
    length=np.sqrt(x*x+y*y+h*h)
    vh=(s*x+mu*h)/length
    l=np.maximum(0,2*h*vh/length-mu)
    g=(norm+mu)*l
    shadow=np.divide(g,g+mu*(np.hypot(a*np.sqrt(np.maximum(0,1-l*l)),l)-l),out=np.zeros_like(g),where=l>0)
    return 1-shadow.mean(),(np.power(1-vh,5)*shadow).mean()


def estimate(a, v):
    x = v / (a + v)
    p = .18093504+x*(.62809668+x*(-.36765377+x*(-2.25282702+1.84855693*x)))
    q = -.04460033+x*(-3.61981609+x*(9.93265022-6.92973570*x))
    r = 5.09857738+x*(-6.70264012+2.80348253*x)
    loss = np.clip(x*(p+a*(q+a*(r+a*(-2.18159290+2.26853648*x)))), 0, .70)
    num = (.8917665+v*(-2.7629966+v*(2.8613654-.9748153*v))
           +a*(-.4929835+v*(.9454139-.5818575*v)+a*(.4375157-.1490439*v-.2156453*a)))
    den = (1+v*(-1.1423359+v*(9.9745548+4.2430091*v))
           +a*(10.5593146+v*(-14.7001292-54.1598446*v)+a*(9.714475+69.8640886*v-7.8269612*a)))
    assert den.min() > 1
    return loss, np.clip(num/den, 0, 1-loss)


def fit():
    # Loss is zero as the view reaches grazing incidence.
    a, v = np.array([(a,v) for a in np.linspace(.025,1,41)
                     for v in np.r_[0,.002,.008,np.linspace(.025,1,41)]]).T
    x = v / (a+v)
    basis = np.stack([x**(k+1)*a**j for j in range(4) for k in range(5-j)], axis=1)
    loss = [integrate(*pair,96)[0] for pair in zip(a,v)]
    print('loss', np.linalg.lstsq(basis,loss,rcond=None)[0])

    a, v = np.array([(a,v) for a in np.linspace(.025,1,40)
                     for v in np.r_[0,.001,.005,.01,np.linspace(.025,1,40)]]).T
    edge = np.array([integrate(*pair,128)[1] for pair in zip(a,v)])[:,None]
    basis = np.stack([np.ones_like(a),a,v,a*v,v*v,a*a,v**3,a*v*v,a*a*v,a**3], axis=1)
    weight = 1
    for _ in range(6):
        system = np.c_[basis,-edge*basis[:,1:]]
        coeff = np.linalg.lstsq(weight*system,weight*edge,rcond=None)[0].ravel()
        weight = 1/np.maximum(.001,abs(1+basis[:,1:]@coeff[10:]))[:,None]
    print('edge',coeff)


def audit_lobes():
    # A constant incoming field removes direction sampling noise. Check
    # the lobe estimator separately from the approximations in the BSDF.
    f, base = np.meshgrid(np.array([.001, .04, .5, .95, .999], dtype='f'),
                          np.array([0, .01, .1, .5, 1], dtype='f'))
    q = np.minimum(.9, f/(f+(1-f)*np.maximum(.05,base)))
    assert np.all((q > 0) & (q < 1))
    specular = f/q
    diffuse = base*((1-f)/(1-q))
    expected = f + (1-f)*base
    np.testing.assert_allclose(q*specular+(1-q)*diffuse, expected, atol=2e-7)
    # A throughput heuristic is not a universal variance guarantee.
    before = f*(1-f)*(1-base)**2
    after = q*(1-q)*(specular-diffuse)**2
    assert after[2,1] < before[2,1] and after[-1,-1] > before[-1,-1]


def audit():
    audit_lobes()
    a,v = np.array([(a,v) for a in np.geomspace(.025,1,28)
                    for v in np.r_[0,np.geomspace(.0001,1,36)]]).T
    loss,edge = np.array([integrate(*pair,256) for pair in zip(a,v)]).T
    fitted,tail = estimate(a.astype('f'),v.astype('f'))
    # At alpha=1 the correlated masking term integrates analytically.
    nz = (a==1) & (v>0)
    np.testing.assert_allclose(loss[nz],v[nz]*np.log1p(1/v[nz]),atol=.001)
    for f0 in (0.04, 0.5, 1.0):
        scale = 1-(f0+(1-f0)/21)*fitted
        measured = (f0*(1-loss)+(1-f0)*edge)/scale
        predicted = (f0*(1-fitted)+(1-f0)*tail)/scale
        error = measured-predicted
        print(f0,'mean abs',np.mean(abs(error)),'range',error.min(),error.max())
        assert np.all(np.isfinite(error)) and np.max(abs(error)) < .06


if __name__ == '__main__':
    import sys
    if '--fit' in sys.argv:
        fit()
    audit()
