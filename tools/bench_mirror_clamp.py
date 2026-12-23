"""Paired DXR history tests against independent two-render Mitsuba references."""
import json,random,sys
import numpy as np
from mirror_clamp_scenes import mirror,root,reference

scenes=("base","camera","target","enter","dim","bright","middle","drift6")
seeds=tuple(range(22001,22025,2))
modes=(5,6,7,12,13,14,15,16)
def stats(image,ref,mask):
    diff=image.astype(float)-ref
    sq=np.mean(diff**2,axis=2)
    return dict(mse=sq.mean(),l2=np.sqrt(sq.mean()/np.mean(ref**2)),
                roi=sq[mask].mean(),bias=diff[mask].mean(),large=int((abs(diff[mask]).max(-1)>.1).sum()))

def run(trials=seeds,runs=31):
    assert "--pairs" in sys.argv
    refs={name:reference(name) for name in scenes}
    rows=[]
    for seed in trials:
        old=mirror.render("base",seed,16,True,runs=1)[0]
        old.astype("<f4").tofile(root/"prev.raw")
        for i,name in enumerate(scenes):
            ref=refs[name]
            fresh=mirror.render(name,seed+1,4,True,runs=1)[0]
            def method(mode,n=1):
                return mirror.render(name,seed+1,4,True,mode,3,"base",n,edge=True)
            hist,mask,_,_=method(3)
            variance,valid,_,_=method(17)
            np.testing.assert_array_equal(mask,valid)
            assert mask.any() and np.isfinite(variance).all()
            v=variance[mask,0].astype(float)
            assert v.min()>=0
            delta=hist[mask].astype(float)-fresh[mask]
            r=np.sum(delta**2,axis=1)
            ratio=v/np.maximum(r,1e-30)
            beta={5:.5,6:.8,12:v/np.maximum(1e-7,1.25*v+r),
                  14:.8*np.minimum(1,3*np.sqrt(ratio)),15:.8*np.minimum(1,np.sqrt(ratio)),
                  16:.8*np.minimum(1,4*ratio)}
            prior=np.maximum(1e-6,.01*np.sum(hist[mask].astype(float)**2,axis=1))
            beta[7]=prior/(1.25*prior+r)
            order=list(modes)
            random.Random(seed*17+i).shuffle(order)
            original=stats(fresh,ref,mask)
            ray_count=None
            for mode in order:
                img,used,rays,t=method(mode,runs)
                meta=json.loads((root/"test.pfm.json").read_text())
                b=np.array(meta["baseline_ms"])
                assert t.shape==b.shape and b.min()>0 and np.isfinite(img).all()
                assert ray_count is None or ray_count==rays
                ray_count=rays
                np.testing.assert_array_equal(mask,used)
                np.testing.assert_array_equal(img[~mask],fresh[~mask])
                check=None
                if mode in beta:
                    expected=fresh[mask]+np.asarray(beta[mode]).reshape(-1,1)*delta
                    check=float(abs(img[mask]-expected).max())
                    np.testing.assert_allclose(img[mask],expected,atol=3e-6,rtol=1e-5)
                rows.append(dict(seed=seed,scene=name,mode=mode,accepted=int(mask.sum()),rays=rays,
                    zero=int((v==0).sum()),max_check=check,reference=original,**stats(img,ref,mask),
                    times=t.tolist(),baseline=b.tolist()))
            print(seed,name,int(mask.sum()),flush=True)
        (root/f"pairs-{seed}.json").write_text(json.dumps(rows[-len(scenes)*len(modes):],allow_nan=False)+"\n")
    return rows

if __name__=="__main__":
    run()
