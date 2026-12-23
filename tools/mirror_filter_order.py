"""Axis order ablation on paired native DXR data and Mitsuba references."""
from bench_mirror_filter import render,bilateral,load,np,root,N
import json,time

def run():
    assert N==192
    frames=(0,3,7,10,17,23)
    refs={i:load(i).mean(0) for i in frames}
    rows=[]
    for seed in range(151000,151128,32):
        for mode in (0,12):
            data,_=render("build/rt_dxr",mode,0,0,seed)
            gpu,_=render("build/rt_dxr",mode,2,.65,seed)
            for i in frames:
                x=data[i,...,:3].astype(float)
                start=time.perf_counter()
                hv=bilateral(x,.65,2)
                mid=time.perf_counter()
                vh=bilateral(x.swapaxes(0,1),.65,2).swapaxes(0,1)
                avg=(hv+vh)*.5
                end=time.perf_counter()
                np.testing.assert_allclose(hv,gpu[i,...,:3],rtol=1e-6,atol=4e-6)
                def mse(y): return np.mean((y-refs[i])**2)
                gain=np.mean((hv-vh)**2)/4
                np.testing.assert_allclose(mse(avg),(mse(hv)+mse(vh))/2-gain,atol=1e-14)
                rows.append(dict(seed=seed,mode=mode,frame=i,hv=mse(hv),vh=mse(vh),
                    avg=mse(avg),gain=gain,hv_ms=(mid-start)*1000,both_ms=(end-start)*1000))
    for mode in (0,12):
        r=[v for v in rows if v["mode"]==mode]
        print(mode,*[round(np.mean([v[k] for v in r])*1e4,4) for k in ("hv","vh","avg","gain")],
              sum(v["avg"]<v["hv"] for v in r),sum(v["avg"]<min(v["hv"],v["vh"]) for v in r),
              *[round(np.median([v[k] for v in r]),3) for k in ("hv_ms","both_ms")])
    (root/"order.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")

if __name__=="__main__":
    run()
