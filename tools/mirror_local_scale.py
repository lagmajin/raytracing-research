"""#22: compare scene-independent and local RGB scales on the same DXR input."""
import json,time
from bench_mirror_filter import render,load,np,N,root,bilateral

def local(a,k,lap):
    # Symmetric extension. Sum over RGB is the covariance trace.
    v=np.pad(a,((2,2),(2,2),(0,0)),mode="symmetric")
    window=np.lib.stride_tricks.sliding_window_view(v,(5,5),axis=(0,1))
    mu=window.mean(axis=(-1,-2))
    var=np.zeros((N,N))
    for i in range(5):
        for j in range(5):
            d=window[...,i,j]-mu
            var+=np.einsum("ijk,ijk->ij",d,d)/25
    scale=np.maximum(k*k*var,1e-20)
    total=np.zeros_like(a)
    norm=np.zeros_like(var)
    for i in range(5):
        for j in range(5):
            q=window[...,i,j]
            d=q-a
            r=np.einsum("ijk,ijk->ij",d,d)/scale
            w=np.exp(-.5*((i-2)**2+(j-2)**2)-(np.sqrt(r) if lap else .5*r))
            total+=q*w[...,None]
            norm+=w
    return total/norm[...,None]

if __name__=="__main__":
    assert N==192
    frames=(0,3,7,10,17,23)
    refs={i:load(i).mean(0) for i in frames}
    rows=[]
    for mode in (0,12):
        for seed in (135000,135032,135064,135096):
            images,_=render("build/rt_dxr",mode,0,0,seed)
            for i in frames:
                a=images[i,...,:3].astype(float)
                for scheme,k in [("raw",0),("fixed",.65)]+[(s,k) for s in ("lap","gauss") for k in (.5,1.,2.)]:
                    start=time.perf_counter()
                    if scheme=="raw": out=a
                    elif scheme=="fixed":
                        out=bilateral(a,k,1)
                    else: out=local(a,k,scheme=="lap")
                    elapsed=(time.perf_counter()-start)*1000
                    # Exclude borders so edge extension cannot change comparison.
                    err=(out-refs[i])[2:-2,2:-2]
                    rows.append(dict(mode=mode,seed=seed,i=i,scheme=scheme,k=k,
                        mse=np.mean(err**2),ms=elapsed))
            print(mode,seed,flush=True)
    (root/"local.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
    for m in (0,12):
        for s,k in sorted(set((r["scheme"],r["k"]) for r in rows)):
            g=[r for r in rows if (r["mode"],r["scheme"],r["k"])==(m,s,k)]
            print(m,s,k,round(np.mean([r["mse"] for r in g])*1e4,4),round(np.median([r["ms"] for r in g]),2))
