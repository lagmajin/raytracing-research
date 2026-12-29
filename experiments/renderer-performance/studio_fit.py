"""Fit the tiny Studio networks with NumPy. Pass the exported atlas directory."""
import argparse
from pathlib import Path
import numpy as np


def codec(folder):
    # Shared monotone 1-hidden-unit residual ReLU decoder. Invert analytically,
    # train the skip slope (output at the hinge) against quantized round trips.
    hist=np.zeros(65536)
    for path in sorted(folder.glob("*-mapStudio*.pfm")):
        with path.open("rb") as f:
            assert f.readline().strip()==b"PF"
            assert f.readline().split()==[b"1024",b"1024"]
            assert float(f.readline())==-1
            x=np.fromfile(f,dtype="<f4")
        hist+=np.bincount(np.rint(x*65535).astype(int),minlength=len(hist))
    if not hist.sum():
        raise ValueError("no Studio atlases")
    x=np.linspace(0,1,len(hist))
    for levels in (31,63):
        k=(levels+1)//2
        def loss(h):
            z=np.where(x<h,x*k/h,k+(x-h)*(levels-k)/(1-h)).round()
            y=z*h/k+np.maximum(z-k,0)*((1-h)/(levels-k)-h/k)
            return np.sqrt(np.average((x-y)**2,weights=hist))
        print("texture RMSE, hinge",min((loss(i/255),i/255) for i in range(35,185)),
              "linear",loss(k/levels))


def sampling():
    # Synthetic path distributions: log-normal brightness, occasional occlusion.
    rng=np.random.default_rng(42)
    n=120000
    signal=10**rng.uniform(-3,1,(n,1))
    paths=signal*rng.lognormal(0,rng.uniform(0,1,(n,1)),(n,12))
    paths*=rng.random(paths.shape)>rng.uniform(0,.5,(n,1))
    prefix=paths[:,:6]
    mean=prefix.mean(1)
    scale=np.maximum(.02,mean)
    cv=prefix.std(1,ddof=1)/scale
    last=np.abs(prefix[:,-1]-mean)/scale
    # Predict the probability of a small change after six further paths.
    target=np.abs(paths.mean(1)-mean)<.12*scale
    features=np.column_stack([np.maximum(0,1-cv),np.maximum(0,.5-last),
                              np.maximum(0,1-mean*10),np.ones(n)])
    print("adaptive readout",np.linalg.lstsq(features,target,rcond=None)[0])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    sampling()
    codec(parser.parse_args().folder)
