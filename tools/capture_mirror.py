"""Extract dynamic mirror reprojections from DXR for repeatable policy replays."""
from pathlib import Path
import argparse,json,subprocess
import numpy as np
from mirror_clamp_scenes import mirror,root,scene,reference
from reference import read_pfm
folder=root/"sequence"
folder.mkdir(exist_ok=True)
names=[n for n in ("base","dim","base","bright","camera","target","enter","middle") for _ in range(4)]
names+=[f"drift{j}" for j in range(1,9)]+["base"]*4
N=mirror.N
trials=16
def first_seed(t):
    return 42000+t*32

def extract(exe,t,check):
    name=names[t]
    old=names[max(0,t-1)]
    target=folder/"capture.pfm"
    path=scene(name)
    prev=folder/"prev.raw"
    shifts=list(map(str,np.subtract(mirror.frames[old],mirror.frames[name])))
    def render(mode,seed,n):
        cmd=[exe,path,target,"4",str(seed),"5","--camera-strata","--resident",str(n)]
        if mode:
            cmd+=["--mirror-history",prev,str(mode),"3",*shifts,"--mirror-edge"]
        subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
        img=read_pfm(target)
        if mode in (0,18):
            return img,None
        return img,np.fromfile(str(target)+".mask",dtype=np.uint8).reshape(N,N)>0
    prior=reference(old).astype("<f4")
    prior.tofile(prev)
    # The input is ignored for mode 18. Only geometry determines availability.
    img,_=render(18,first_seed(t),trials)
    records=np.fromfile(str(target)+".features",dtype="<f4").reshape(trials,3,N,N,4)
    assert np.isfinite(records).all()
    np.testing.assert_array_equal(img,records[-1,0,:,:,:3])
    assert (records[:,0,:,:,3]>=0).all()
    np.testing.assert_array_equal(records[:,1:],np.broadcast_to(records[0,1:],records[:,1:].shape))
    uv=records[0,2,:,:,:2]
    k=records[0,1,:,:,3].astype(int)-1
    valid=k>=0
    expected=records[0,1,:,:,:3]
    idx=np.floor(uv).astype(int)
    np.testing.assert_array_equal(k[valid],(idx[...,1]*N+idx[...,0])[valid])
    assert np.all((idx[valid]>=1)&(idx[valid]<N-1))
    errors={}
    if check:
        seed=first_seed(t)+trials-1
        fresh=render(0,seed,1)[0]
        np.testing.assert_array_equal(fresh,img)
        history=prior.reshape(-1,3)[k]
        mask=valid & (np.max(abs(history-expected),axis=-1)<=.6)
        delta=history-img
        r=np.sum(delta.astype(float)**2,axis=-1)
        v=records[-1,0,:,:,3].astype(float)
        for mode,beta in [(6,.8),(12,v/np.maximum(1e-7,1.25*v+r)),
                          (14,.8*np.minimum(1,3*np.sqrt(v/np.maximum(r,1e-30))))]:
            actual,used=render(mode,seed,1)
            np.testing.assert_array_equal(mask,used)
            cpu=img+np.where(mask,beta,0)[...,None]*delta
            np.testing.assert_allclose(cpu,actual,atol=3e-6,rtol=1e-5)
            errors[str(mode)]=float(abs(cpu-actual).max())
    np.savez_compressed(folder/f"{t:02d}.npz",samples=records[:,0],uv=uv,expected=expected,k=k.astype(np.int32))
    return dict(frame=t,pose=name,old=old,available=int(valid.sum()),seed=first_seed(t),n=trials,errors=errors)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",default="build/rt_dxr")
    args=p.parse_args()
    rows=[]
    for t in range(len(names)):
        rows.append(extract(args.exe,t,t in (0,4,12,16,20,24,28,32,38,40)))
        (folder/"checks.json").write_text(json.dumps(rows,indent=1)+"\n")
        print(t,names[t],rows[-1]["available"],rows[-1]["errors"],flush=True)
