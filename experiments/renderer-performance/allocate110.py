"""Kitchen light-only directional quadrature, without geometry or shadows."""
from pathlib import Path
import numpy as np

lamps = {}
quads = []
for line in Path('out/interiors/kitchen/kitchen.rt').open():
    w = line.split()
    if w[:1] == ['material'] and w[2]=='light':
        lamps[w[1]] = float(w[3])
    if w[:1] == ['quad'] and w[1] in lamps:
        quads.append((lamps[w[1]],np.array(w[2:],float).reshape(3,3)))
assert len(quads)==4
i = np.arange(65536)
y = (i+.5)/len(i)
r = np.sqrt(1-y*y)
phi = i*np.pi*(3-np.sqrt(5))
d = np.stack([r*np.sin(phi),y,r*np.cos(phi)],axis=1)
for eye in [[0,0,0],[-1,0,-1],[1,0,-2]]:
    radiance = np.zeros(len(i))
    nearest = np.full(len(i),np.inf)
    for power,(a,u,v) in quads:
        # Solve origin + t*d = a + s*u + h*v.
        basis = np.linalg.inv(np.stack([u,v,np.cross(u,v)],axis=1))
        q = basis@(eye-a)
        dirs = d@basis.T
        t = -q[2]/dirs[:,2]
        uv = q[:2]+t[:,None]*dirs[:,:2]
        use = (t>0)&(t<nearest)&((uv>=0)&(uv<=1)).all(axis=1)
        nearest[use] = t[use]
        radiance[use] = power
    b = y/y.sum()
    f = radiance*b
    def variance(offset,n):
        light = np.maximum(0,radiance-offset)
        p = light/light.sum()
        # Balance weights with n NEE and 8-n cosine draws.
        den = n*p+(8-n)*b
        assert np.all(den>0)
        g = f/den
        assert abs(n*(p*g).sum()+(8-n)*(b*g).sum()-f.sum())<1e-10
        return sum(k*(q*(g-(q*g).sum())**2).sum() for k,q in [(n,p),(8-n,b)])
    for offset in [0,radiance.mean()]:
        variances = [variance(offset,n) for n in range(1,8)]
        print(eye,offset,variances[3],np.argmin(variances)+1,min(variances))
