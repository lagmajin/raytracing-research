"""Paired resident history and spatial filtering. Times exclude startup and disk."""
import argparse,json,random,subprocess
from pathlib import Path
from mirror_filter_scenes import base,poses,positions,N,root,load,np

def bilateral(a,sigma,passes):
    for rx,ry in ([(2,2)] if passes==1 else [(2,0),(0,2)]):
        total=np.zeros_like(a,dtype=float)
        norm=np.zeros_like(total[...,:1])
        for y in range(-ry,ry+1):
            for x in range(-rx,rx+1):
                s=(slice(max(0,-y),min(N,N-y)),slice(max(0,-x),min(N,N-x)))
                v=np.roll(a,(-y,-x),axis=(0,1))[s]
                w=np.exp(-.5*(x*x+y*y+np.sum((v-a[s])**2,axis=-1,keepdims=True)/sigma**2))
                total[s]+=v*w
                norm[s]+=w
        a=total/norm
    return a

def render(exe,mode,passes,sigma,seed,slots=3,spp=4):
    raw=root/"motion.raw"
    cmd=[exe,base,raw,str(spp),str(seed),"5","--camera-strata","--stream",poses,str(slots),str(mode)]
    if passes:
        cmd+=["--mirror-filter",str(passes),str(sigma)]
    subprocess.run(cmd,check=True)
    stats=json.loads(Path(str(raw)+".json").read_text())
    data=np.fromfile(raw,"<f4").reshape(len(positions),N,N,4)
    assert np.isfinite(data).all()
    if mode>=19:
        assert np.isin(data[...,3],[1,3]).all()
        assert stats["pilot_bytes"]==16*N*N and stats["history_bytes"]==0
    else:
        assert np.all(data[::8,...,3]==1)
    assert stats["reuse_mode"]==mode and stats["filter_passes"]==(2 if passes==6 else (1 if passes>=3 else passes))
    assert stats.get("filter_kind",stats["filter_passes"])==passes
    return data,stats

def check(exe):
    fresh=render(exe,0,0,0,301)[0]
    for m in (1,6,12,14,15):
        a=render(exe,m,0,0,301)[0]
        mask=a[...,3]==1
        assert not mask.all() and np.array_equal(a[mask],fresh[mask])
        if m!=12: continue
        assert np.array_equal(a,render(exe,m,0,0,301,1)[0])
        for p in (1,2):
            b=render(exe,m,p,.25,301)[0]
            assert np.array_equal(a[...,3],b[...,3])
            for i in (0,7,23):
                ref=bilateral(a[i,...,:3].astype(float),.25,p)
                np.testing.assert_allclose(b[i,...,:3],ref,atol=3e-6,rtol=1e-6)
                print(i,p,np.max(abs(b[i,...,:3]-ref)),flush=True)

def reference():
    ref=np.stack([load(i).mean(0) for i in range(len(positions))])
    edge=np.zeros(ref.shape[:-1],bool)
    for axis in (1,2):
        hit=np.linalg.norm(np.diff(ref,axis=axis),axis=-1)>.1
        edge.swapaxes(0,axis)[:-1]|=hit.swapaxes(0,axis)
        edge.swapaxes(0,axis)[1:]|=hit.swapaxes(0,axis)
    return ref,edge

def measure(exe,config,seed,ref,edge):
    m,p,s=config[:3]
    spp=config[3] if len(config)>3 else 4
    a,t=render(exe,m,p,s,seed,spp=spp)
    err=a[...,:3]-ref
    mse=(err**2).mean(-1)
    as_ms,trace,copy,latency=np.array(t["timings"]).T
    gpu=as_ms+trace+t["filter_ms"]+copy
    pilot={}
    if m>=19:
        skipped=a[...,3]==3
        count={21:4,22:2,24:2,27:2,28:2,29:2,30:2,31:4}.get(m,1)
        pilot=dict(samples=count+spp*(1-skipped.mean()),miss=int(np.sum(skipped&edge)),
                   edges=int(edge.sum()),miss_mse=mse[skipped&edge].mean() if np.any(skipped&edge) else 0.,
                   large=int(np.sum((np.max(abs(err),axis=-1)>.1)&skipped)))
    return dict(**pilot,seed=seed,spp=spp,mode=m,passes=p,sigma=s,used=float(np.mean(a[...,3]>1)),
        mse=mse.mean(),edge=mse[edge].mean(),bulk=mse[~edge].mean(),
        temporal=np.mean(np.diff(err,axis=0)**2),wall=t["wall_ms"]/len(a),
        trace=trace.mean(),filter=np.mean(t["filter_ms"]),gpu=gpu.mean(),p95=np.percentile(gpu,95))

def bench(exe,configs,seeds,name):
    ref,edge=reference()
    print("edge fraction",edge.mean(),flush=True)
    rows=[]
    for seed in seeds:
        order=list(configs)
        random.Random(seed).shuffle(order)
        for cfg in order:
            rows.append(measure(exe,cfg,seed,ref,edge))
            print(seed,cfg,round(rows[-1]["mse"]*1e4,4),round(rows[-1]["wall"],4),flush=True)
        (root/(name+".json")).write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--exe",default="build/rt_dxr")
    ap.add_argument("--confirm",action="store_true")
    ap.add_argument("--check",action="store_true")
    ap.add_argument("--seeds",type=int,default=12)
    args=ap.parse_args()
    if args.check:
        check(args.exe)
    elif args.confirm:
        configs=[(0,0,0,4),(0,0,0,9),(0,0,0,16),(12,0,0,4),
                 (0,1,.65,4),(0,2,.65,4),(12,2,.65,4),(12,2,1.5,4)]
        bench(args.exe,configs,range(73000,73000+args.seeds*32,32),"confirm")
    else:
        configs=[(m,0,0) for m in (0,1,6,12,14,15)]
        configs+=[(m,p,s) for m in (0,12) for p in (1,2) for s in (.08,.25,.65,1.5)]
        bench(args.exe,configs,range(1401,1401+args.seeds),"screen")
