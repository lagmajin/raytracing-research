"""White-furnace audit for Smith GGX. Deterministic VNDF cap quadrature."""
import numpy as np


def escape(alpha, mu, steps=128):
    # Stretch view, draw on spherical cap, unstretch the half vector.
    u = (np.arange(steps) + .5) / steps
    z = 1 - u[:, None] * (1 + mu / np.hypot(mu, alpha*np.sqrt(1-mu*mu)))
    s = np.sqrt(1-mu*mu)
    norm = np.hypot(alpha*s, mu)
    r = np.sqrt(1-z*z)
    x = alpha * (alpha*s/norm + r*np.cos(2*np.pi*u))
    y = alpha * r*np.sin(2*np.pi*u)
    h = mu/norm + z
    nl = np.maximum(0, 2*h*(s*x + mu*h)/(x*x+y*y+h*h) - mu)
    return np.mean(2*nl / (nl + np.sqrt(alpha**2+(1-alpha**2)*nl**2)))


def basis(a, v):
    t = a/(a+v)
    return (1-a)*np.array([a,a*a,a*a*a,t,t*t,t*t*t,a*t,a*t*t,a*a*t])


def base(a,v):
    return a-2*(1-np.log(2))*a/(a+v)


if __name__ == '__main__':
    grid = np.linspace(.025, 1, 32)
    pairs = [(a,v) for a in grid for v in np.r_[0., .005, grid]]
    x = np.array([basis(a,v) for a,v in pairs])
    loss = np.array([1-escape(a,v) for a,v in pairs])
    fit = np.linalg.lstsq(x,loss-np.array([base(*q) for q in pairs]),rcond=None)[0]
    print('coefficients',fit)
    # Shifted grid and independent angular resolution for validation.
    pairs = [(a,v) for a in np.linspace(.025,1,25) for v in np.linspace(0,1,26)]
    loss = np.array([1-escape(a,v,256) for a,v in pairs])
    prediction = np.array([base(a,v)+basis(a,v)@fit for a,v in pairs])
    # Match the rounded shader expression on CPU, without assuming GPU FMA.
    a, v = np.asarray(pairs, dtype=np.float32).T
    t = a/(a+v)
    fp = a-.61370564*t+(1-a)*(
        a*(-1.69171831+a*(1.54320451-.24112296*a))+
        t*(1.11897693+a*(2.22616831-1.28336612*a)+t*(-.61022515+.15568469*t-.77486266*a)))
    np.testing.assert_allclose(fp, prediction, atol=1e-6)
    for v in (0., .25, .5, 1.):
        np.testing.assert_allclose(escape(1.,v,256), 2*(1-np.log(2))/(1+v), atol=5e-5)
    for name,pred in [('previous',.45*a),('fit',prediction),('cpu32',np.clip(fp,0,.70))]:
        err = (1-loss)/(1-pred)-1
        print(name,abs(err).mean(),err.min(),err.max())
