"""Reduced numerical probes, not reproductions of full light transport algorithms."""
import json
import time
import numpy as np

rng=np.random.default_rng(130)
def report(label, **data):
    print(json.dumps(dict(probe=label,**data)))

# CN-07: integrate exp(-x) over optical depth [0,10]. Reuse one collision
# location for two equal channels vs two independent locations.
n=100000
x=rng.exponential(size=(2,n))
v=(x<10)*np.exp(-0.4*x)
report('CN07',truth=(1-np.exp(-14))/1.4,mean=v[0].mean(),
       reused_var=v[0].var(),independent_var=v.mean(axis=0).var())

# RU-01: textured Lambertian patch, step in irradiance, no direct component.
x=np.arange(512)
a=np.where(x%2,.1,.9)
e=np.where(x<256,.2,1.)
light=e+rng.normal(size=(512,512))*.15
blur=(np.roll(light,1,axis=1)+2*light+np.roll(light,-1,axis=1))*.25
edges=[0,255,256,511]
report('RU01',raw=np.mean(((light-e)*a)**2),filtered=np.mean(((blur-e)*a)**2),
       edge_bias=np.max(abs((blur.mean(axis=0)-e)[edges]*a[edges])))

# RU-02: standard normal target. Metropolis correction for Langevin proposal.
for step in (0.,.75):
    z=0.
    values=[]
    start=time.perf_counter()
    for _ in range(41000):
        if not step:
            z=rng.normal()
        else:
            rho=1-step*step/2
            proposal=rho*z+step*rng.normal()
            ratio=(z*z-proposal*proposal+((proposal-rho*z)**2-(z-rho*proposal)**2)/step**2)/2
            if np.log(rng.random())<ratio:
                z=proposal
        values.append(z)
    elapsed=time.perf_counter()-start
    v=np.array(values[1000:])
    ess=len(v)*v.var()/(100*v.reshape(-1,100).mean(axis=1).var(ddof=1))
    report('RU02',step=step,mean=v.mean(),ess=ess,ess_per_s=ess/elapsed)

# RU-03: three discrete proposals. Fit constant coefficients for unbiased
# estimates on independent pilot samples, evaluate on a separate stream.
p=np.array([[.8,.1,.1],[.1,.8,.1],[.1,.1,.8]])
f=np.array([.55,.35,.10])
def draw(n):
    return np.stack([(f/q)[rng.choice(3,n,p=q)] for q in p])
w=1/draw(4096).var(axis=1)
w/=w.sum()
samples=draw(100000)
report('RU03',weights=w.tolist(),mean=(w@samples).mean(),
       uniform_var=samples.mean(axis=0).var(),fit_var=(w@samples).var())

# RU-04: finite aperture symmetry and a clipped pupil counterexample.
theta=(np.arange(4096)+.5)*2*np.pi/4096
for clip in (False,True):
    x=np.cos(theta)
    flux=(1+.2*x*x)*(x<.4 if clip else 1.)
    report('RU04',clipped=clip,full=flux.mean(),
           half=flux[x<0].mean(),abs_error=abs(flux.mean()-flux[x<0].mean()))
