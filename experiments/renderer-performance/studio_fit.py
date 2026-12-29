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
    # Match the shader's prefix moments and the new sample innovation.
    rng=np.random.default_rng(42)
    n=120000
    signal=10**rng.uniform(-3,1,(n,1,1))*rng.uniform(.15,1,(n,1,3))
    paths=signal*rng.lognormal(0,rng.uniform(0,1,(n,1,1)),(n,12,1))
    paths*=rng.random((n,12,1))>rng.uniform(0,.5,(n,1,1))
    paths*=rng.uniform(.8,1.2,paths.shape)
    count=rng.integers(4,11,n)
    norm=lambda x:np.linalg.norm(x,axis=1)
    mask=np.arange(12)[None,:,None]<count[:,None,None]
    mean=(paths*mask).sum(1)/count[:,None]
    scale=np.maximum(.02,norm(mean))
    cv=np.sqrt((((paths-mean[:,None])**2)*mask).sum((1,2))/(count-1))/scale
    sample=paths[np.arange(n),count]
    last=norm(sample-mean)/scale
    after=mean+(sample-mean)/(count+1)[:,None]
    target=norm(paths.mean(1)-after)<.12*scale
    features=np.column_stack([np.maximum(0,1-cv),np.maximum(0,.5-last),
                              np.maximum(0,1-scale*10),count/12,np.ones(n)])
    print("adaptive readout",np.linalg.lstsq(features,target,rcond=None)[0])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    sampling()
    codec(parser.parse_args().folder)
