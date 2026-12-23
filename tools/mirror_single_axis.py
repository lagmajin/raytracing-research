"""Estimate the marginal quality and CPU cost of the second bilateral axis."""
from bench_mirror_filter import bench,render,load,np,root,N
import json,time,random

def axis(a,d):
    x=np.swapaxes(a,0,d)
    sums=np.zeros_like(x)
    weights=np.zeros_like(x[...,0])
    for j in range(-2,3):
        k=slice(max(0,-j),min(N,N-j))
        v=x[max(0,j):min(N,N+j)]
        delta=x[k]-v
        w=np.exp(-.5*(j*j+np.einsum("ijk,ijk->ij",delta,delta)/.65**2))
        sums[k]+=w[...,None]*v
        weights[k]+=w
    return np.swapaxes(sums/weights[...,None],0,d)

def run():
    assert N==192
    frames=(0,3,7,10,17,23)
    refs={i:load(i).mean(0) for i in frames}
    rows=[]
    for seed in range(155000,155192,32):
        for mode in (0,12):
            data,_=render("build/rt_dxr",mode,0,0,seed)
            for i in frames:
                a=data[i,...,:3].astype(float)
                methods={"h":lambda:axis(a,1),"v":lambda:axis(a,0),"hv":lambda:axis(axis(a,1),0)}
                order=list(methods)
                rng=random.Random(seed+i)
                samples={k:[] for k in order}
                out={k:f() for k,f in methods.items()}
                for rep in range(3):
                    rng.shuffle(order)
                    for k in order:
                        t=time.perf_counter()
                        b=methods[k]()
                        samples[k].append((time.perf_counter()-t)*1000)
                        np.testing.assert_array_equal(b,out[k])
                for k,b in dict(raw=a,**out).items():
                    rows.append(dict(seed=seed,mode=mode,frame=i,method=k,
                        mse=np.mean((b-refs[i])**2),ms=np.median(samples[k]) if k!="raw" else None))
        print(seed,flush=True)
    (root/"single-axis.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
    for m in (0,12):
        for k in ("raw","h","v","hv"):
            g=[r for r in rows if r["mode"]==m and r["method"]==k]
            print(m,k,np.mean([r["mse"] for r in g])*1e4,np.median([r["ms"] or 0 for r in g]))
if __name__=="__main__":
    import sys
    if "--gpu" in sys.argv:
        x,_=render("build/rt_dxr",12,0,0,162000)
        y,_=render("build/rt_dxr",12,7,.65,162000)
        for i in (0,7,23):
            np.testing.assert_allclose(y[i,...,:3],axis(x[i,...,:3].astype(float),0),atol=3e-6,rtol=1e-6)
        bench("build/rt_dxr",[(m,f,.65 if f else 0) for m in (0,12) for f in (0,2,7)],
              range(163000,163192,32),"single-gpu")
    else:
        run()
