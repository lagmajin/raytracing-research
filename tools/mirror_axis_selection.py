"""Orientation-equivariant single-axis selection from noisy color neighbors."""
from mirror_single_axis import axis,render,load,np,root,N
import json,time

def select(x):
    p=np.pad(x,((1,1),(1,1),(0,0)),mode="edge")
    def score(a,b):
        d=a-b
        return np.einsum("ijk,ijk->ij",d,d)
    h=score(p[1:-1,:-2],p[1:-1,2:])
    v=score(p[:-2,1:-1],p[2:,1:-1])
    # For a tie, avoid an arbitrary orientation.
    return np.where((v<h)[...,None],axis(x,0),np.where((h<v)[...,None],axis(x,1),x))

if __name__=="__main__":
    import sys
    if "--gpu" in sys.argv:
        from bench_mirror_filter import bench
        x,_=render("build/rt_dxr",12,0,0,177000)
        y,_=render("build/rt_dxr",12,8,.65,177000)
        for i in (0,7,23):
            d=np.abs(y[i,...,:3]-select(x[i,...,:3]))
            print(i,np.max(d),np.sum(d.max(-1)>3e-6),flush=True)
            assert np.mean(d.max(-1)>3e-6)<.001
        bench("build/rt_dxr",[(m,f,.65 if f else 0) for m in (0,12) for f in (0,2,7,8)],
              range(178000,178192,32),"direction-gpu")
        sys.exit()
    assert N==192
    frames=(0,3,7,10,17,23)
    refs={i:load(i).mean(0) for i in frames}
    rows=[]
    for seed in range(173000,173192,32):
        for mode in (0,12):
            data,_=render("build/rt_dxr",mode,0,0,seed)
            for i in frames:
                x=data[i,...,:3].astype(float)
                start=time.perf_counter()
                result=select(x)
                ms=(time.perf_counter()-start)*1000
                np.testing.assert_allclose(select(np.rot90(x)),np.rot90(result),atol=1e-12,rtol=0)
                def mse(a): return np.mean((a-refs[i])**2)
                h=axis(x,1)
                v=axis(x,0)
                rows.append(dict(seed=seed,mode=mode,frame=i,ms=ms,adaptive=mse(result),
                         raw=mse(x),vertical=mse(v),horizontal=mse(h),both=mse(axis(h,0))))
    for m in (0,12):
        g=[r for r in rows if r["mode"]==m]
        print(m,*(round(np.mean([r[k] for r in g])*1e4,4) for k in
                   ("raw","horizontal","vertical","both","adaptive")),
              np.median([r["ms"] for r in g]),sum(r["adaptive"]<r["vertical"] for r in g))
    (root/"direction.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
