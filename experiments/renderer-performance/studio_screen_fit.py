"""A learned residual preconditioner for the screened gradient reconstruction."""
import json
from pathlib import Path
import sys
from time import perf_counter
import numpy as np
import cupy as cp


def neighbors(x,xp):
    p=xp.pad(x,((1,1),(1,1),(0,0)),mode="edge")
    return p[:-2,1:-1]+p[2:,1:-1]+p[1:-1,:-2]+p[1:-1,2:]


def learn(screen):
    # Offline, over the entire eigenvalue interval of the Neumann Laplacian.
    # Symmetric ReLU pairs preserve linearity and the sign of the residual.
    t=perf_counter()
    lam=np.linspace(screen,screen+8,8192)
    z=1-lam/(4+screen)
    x=np.stack([z**j for j in range(4)],axis=1)
    c=np.linalg.lstsq(lam[:,None]*x,np.ones(len(x)),rcond=None)[0]
    response=lam*(x@c)
    c*=2/(response.max()+response.min())
    assert np.max(abs(1-lam*(x@c)))<1
    return c.astype("f"),(perf_counter()-t)*1000


def run(image,screen):
    weights,fit=learn(screen)
    scale=np.float32(4+screen)
    truth=cp.asarray(image)
    def op(u):
        return scale*u-neighbors(u,cp)
    rhs=op(truth)
    norm=float(cp.linalg.norm(rhs))
    def solve(mode):
        x=cp.zeros_like(rhs)
        for i in range(1025):
            r=rhs-op(x)
            err=float(cp.linalg.norm(r))/norm
            if err<1e-4:
                return x,i,err
            if mode=="jacobi":
                x+=r/scale
            else:
                update=weights[-1]*r
                for w in weights[-2::-1]:
                    update=w*r+neighbors(update,cp)/scale
                if mode=="relu":
                    update=cp.maximum(update,0)-cp.maximum(-update,0)
                x+=update
        raise ValueError(err)
    for mode in ("jacobi","relu","folded"):
        times=[]
        for j in range(6):
            cp.cuda.get_current_stream().synchronize()
            start=perf_counter()
            x,i,err=solve(mode)
            cp.cuda.get_current_stream().synchronize()
            if j:
                times.append((perf_counter()-start)*1000)
        print(json.dumps(dict(screen=screen,mode=mode,iterations=i,residual=err,
            rmse=float(cp.sqrt(cp.mean((truth-x)**2))),fit_ms=fit if mode!="jacobi" else 0,wall_ms=times)))


if __name__=="__main__":
    img=np.load(Path(sys.argv[1])/"lens0.npz")["crops"][2]
    for screen in (.1,1.,4.):
        run(img,screen)
