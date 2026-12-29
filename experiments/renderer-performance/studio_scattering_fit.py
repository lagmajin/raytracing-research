"""Hold-out planar skin diffusion and reciprocal GGX probes on CUDA."""
import json
from pathlib import Path
import sys
import cupy as cp
from studio_medium_fit import bench
from studio_denoise import np,read_pfm


def skin(folder):
    def image(k):
        return cp.asarray(read_pfm(folder/f"studio-mapStudio{k}.pfm",dtype=np.float32)[:128,:128])
    # Companion plane, opaque border at x=64. Distances in metres.
    y,x=cp.indices((128,128))
    def diffuse(a,guard):
        v=cp.zeros_like(a)
        mass=cp.zeros_like(a)
        d=cp.array([.0016,.0011,.0009],dtype="f")
        for j in range(32):
            angle=j*2.399963
            radius=.012*(j+.5)/32
            dx,dy=round(1000*radius*np.cos(angle)),round(1000*radius*np.sin(angle))
            i,k=cp.clip(x+dx,0,127),cp.clip(y+dy,0,127)
            f=(cp.exp(-radius/d)+cp.exp(-radius/(3*d)))/d
            w=f*((i<64)==(x<64))[:,:,None] if guard else f
            v+=a[k,i]*w
            mass+=w
        return v/mass
    rng=np.random.default_rng(64)
    w=cp.asarray(rng.standard_normal((15,24)),dtype="f")
    def feats(a,guard):
        values=[a]
        for b in (cp.roll(a,1,0),cp.roll(a,-1,0),cp.roll(a,1,1),cp.roll(a,-1,1)):
            values.append(b)
        if guard:
            values[3]=cp.where((x==64)[:,:,None],a,values[3])
            values[4]=cp.where((x==63)[:,:,None],a,values[4])
        return cp.maximum(cp.concatenate(values,axis=-1)@w,0)
    a=image(10)
    h=feats(a,False).reshape(-1,24).astype("d")
    target=diffuse(a,False).reshape(-1,3)
    coef=cp.linalg.solve(h.T@h+.001*cp.eye(24),h.T@target).astype("f")
    b=image(20)
    b[32:94,52:64]+=3
    b[:,64:]=0
    ref,ms=bench(lambda:diffuse(b,True))
    for guard in (False,True):
        pred,nn=bench(lambda:cp.maximum(feats(b,guard)@coef,0))
        print(json.dumps(dict(test="skin",guard=guard,reference_ms=ms,network_ms=nn,
              rmse=float(cp.sqrt(cp.mean((pred-ref)**2))),leak=float(pred[32:94,64].max()),
              rim_rmse=float(cp.sqrt(cp.mean((pred[32:94,52:64]-ref[32:94,52:64])**2))))))


def brdf():
    rng=np.random.default_rng(28)
    mat=cp.asarray(rng.normal(size=(5,48)),dtype="f")
    def evaluate(v,l,c,a):
        dot=v*l+cp.sqrt((1-v*v)*(1-l*l))*c
        h2=cp.clip((v+l)**2/cp.maximum(2+2*dot,1e-8),0,1)
        f=(.6+.4*(1-cp.sqrt(cp.clip((1+dot)*.5,0,1)))**5)/(1-(.6+.4/21)*.45*a)
        def g(x):
            return x+cp.sqrt(a*a+(1-a*a)*x*x)
        return f*a*a/(np.pi*(1-(1-a*a)*h2)**2*g(v)*g(l))
    def features(v,l,c,a):
        dot=v*l+cp.sqrt((1-v*v)*(1-l*l))*c
        h2=cp.clip((v+l)**2/cp.maximum(2+2*dot,1e-8),0,1)
        x=cp.stack([v+l,v*l,cp.log(1.0001-h2),cp.log(a),cp.ones_like(v)],axis=-1)
        return cp.maximum(x@mat,0)
    v,l,c,a=cp.asarray(rng.uniform(size=(4,65536)),dtype="f")
    args=v,l,2*c-1,.1+.85*a
    h=features(*args).astype("d")
    w=cp.linalg.solve(h.T@h+.01*cp.eye(48),h.T@cp.log(evaluate(*args))).astype("f")
    def learned(*x):
        return cp.exp(features(*x)@w)
    # Uniform cosine and azimuth grid with midpoint quadrature.
    l,c=cp.meshgrid((cp.arange(256,dtype="f")+.5)/256,
                    cp.cos((cp.arange(512,dtype="f")+.5)*(2*np.pi/512)))
    l,c=l.ravel(),c.ravel()
    for nv,alpha in ((.5,.5),(.1,.2),(.05,.1)):
        v,a=cp.full_like(l,nv),cp.full_like(l,alpha)
        truth,tm=bench(lambda:evaluate(v,l,c,a))
        pred,nm=bench(lambda:learned(v,l,c,a))
        print(json.dumps(dict(test="metal",nv=nv,alpha=alpha,reference_ms=tm,network_ms=nm,
            reciprocity=float(cp.max(abs(pred-learned(l,v,c,a)))),reference_energy=float(2*np.pi*cp.mean(l*truth)),
            energy=float(2*np.pi*cp.mean(l*pred)),peak_ratio=float(pred.max()/truth.max()),
            rmse=float(cp.sqrt(cp.mean((pred-truth)**2))))))


if __name__=="__main__":
    skin(Path(sys.argv[1]))
    brdf()
