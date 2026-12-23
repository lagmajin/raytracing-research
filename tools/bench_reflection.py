"""Fixed topology specular benchmark. All cameras face -Z, all emitters face -Z."""
from pathlib import Path
import json, subprocess, sys, random
import numpy as np
import mitsuba as mi
from reference import read_pfm,write_pfm,read_scene,mitsuba_scene
mi.set_variant("scalar_rgb")
root=Path("out/reflection")
root.mkdir(exist_ok=True,parents=True)
N=96 if "--pilot" in sys.argv else 192
# Previous and current view x, pattern x, blocker x.
frames={"base":(0,0,3.), "camera":(.075,0,3.), "target":(0,.18,3.),
        "enter":(0,0,.61), "gloss":(.075,0,3.),"double":(.075,0,3.),
        "gloss0":(0,0,3.),"double0":(0,0,3.)}
def make(name):
    x,t,b=frames[name]
    path=root/(name+".rt")
    lines=[f"size {N} {N}",f"camera {x} 0 3.4 {x} 0 0 0 1 0 43",
           "material mirror mirror 1 1 1","material dark diffuse 0.06 0.06 0.06",
           "material a light 2 .4 1.2","material b light .08 .36 .22",
           "material line light .2 2 1.1","material blocker light .7 .1 .4"]
    mat="mirror"
    if name.startswith("gloss"):
        lines.append("material gloss ggx 1 1 1 .125")
        mat="gloss"
    lines.append(f"sphere {mat} -.58 0 0 .53")
    def quad(m,p,u,v):
        lines.append("quad "+m+" "+" ".join(map(str,[*p,*u,*v])))
    # Closed cube.
    for z in [-.48,.48]:
        quad(mat,(.1,-.48,z),(.96,0,0),(0,.96,0))
    for x0 in [.1,1.06]:
        quad(mat,(x0,-.48,-.48),(0,0,.96),(0,.96,0))
    for y in [-.48,.48]:
        quad(mat,(.1,y,-.48),(.96,0,0),(0,0,.96))
    for i in range(-5,6):
        for j in range(-3,3):
            quad("a" if (i+j)%2 else "b",(.64*i+t,.64*j,4.5),(0,.64,0),(.64,0,0))
    quad("line",(1.47+t,-2,4.48),(0,4,0),(.045,0,0))
    quad("blocker",(b,-.38,1.38),(0,.76,0),(.13,0,0))
    if name.startswith("double"):
        quad("mirror",(1.1,-1,3.9),(0,2,0),(.78,0,-.39))
    path.write_text("\n".join(lines)+"\n")
    return path

if __name__=="__main__" and "--refs" in sys.argv:
    for name in frames:
        ref=np.array(mi.render(mitsuba_scene(read_scene(make(name)),mi,5),spp=512,seed=743))
        write_pfm(root/(name+"-mi.pfm"),ref)
        print(name,ref.mean(),flush=True)
    sys.exit()

def unit(x):
    return x/np.maximum(1e-20,np.linalg.norm(x,axis=-1,keepdims=True))
def dot(a,b):
    return (a*b).sum(-1,keepdims=True)
def masks(name):
    # Independent analytic pinhole + sphere and slab test in FP64.
    x=frames[name][0]
    eye=np.array([x,0,3.4])
    y,u=np.mgrid[:N,:N]
    scale=np.tan(np.deg2rad(43/2))
    d=unit(np.stack([(2*(u+.5)/N-1)*scale,(1-2*(y+.5)/N)*scale,-np.ones_like(y)],-1))
    s=np.array([-.58,0,0])
    b=dot(eye-s,d)
    disc=b*b-dot(eye-s,eye-s)+.53**2
    ball=disc[...,0]>0
    p=eye+(-b-np.sqrt(np.maximum(0,disc)))*d
    n=unit(p-s)
    r=d-2*dot(d,n)*n
    q=p+r*(4.5-p[...,2:])/np.maximum(.001,r[...,2:])
    prev=p.copy()
    old=np.array([0,0,3.4])
    for _ in range(8):
        prev=s+.53*unit(unit(old-prev)+unit(q-prev))
    norm=unit(prev-s)
    incoming=unit(prev-old)
    res=np.linalg.norm(incoming-2*dot(incoming,norm)*norm-unit(q-prev),axis=2)
    valid=ball & (r[...,2]>.4) & (abs(q[...,0])<2.9) & (abs(q[...,1])<1.8)
    if name=="camera":
        assert valid.sum()>10 and res[valid].max()<.0002
        print("CPU sphere residual",valid.sum(),res[valid].max())
    inv=1/np.where(d==0,1e-30,d)
    a=(np.array([.1,-.48,-.48])-eye)*inv
    b=(np.array([1.06,.48,.48])-eye)*inv
    cube=np.min(np.maximum(a,b),2)>np.max(np.minimum(a,b),2)
    return ball,cube

def render(name,seed,spp,strata,mode=0,ch=3,old="base",runs=31,edge=False):
    file=root/"test.pfm"
    args=["build/rt_dxr",make(name),file,str(spp),str(seed),"5",
          "--camera-strata" if strata else "--camera-iid","--resident",str(runs)]
    if mode:
        shifts=np.subtract(frames[old],frames[name])
        args+=["--mirror-history",root/"prev.raw",str(mode),str(ch),*map(str,shifts)]
    if mode==9: args+=["--mirror-weights",root/"beta.raw"]
    if edge: args.append("--mirror-edge")
    if mode and "--pairs" in sys.argv:
        args.append("--paired-resident")
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
    meta=json.loads(Path(str(file)+".json").read_text())
    samples=np.array(meta["resident_ms"])
    assert samples.shape==(runs,2) and (samples>0).all()
    used=np.fromfile(str(file)+".mask",dtype="u1").reshape(N,N)>0 if mode else np.zeros((N,N),bool)
    assert used.sum()==meta["reused"]
    return read_pfm(file),used,meta["bounce_rays"],samples

def edge_error(a,b):
    # Symmetric nearest distance between high-contrast edge sets, in pixels.
    def points(img):
        return np.argwhere(np.maximum(np.abs(np.diff(img,axis=0,prepend=img[:1])).max(2),
                             np.abs(np.diff(img,axis=1,prepend=img[:,:1])).max(2))>.45)
    x,y=points(a),points(b)
    if not len(x) or not len(y): return None
    dist=np.sqrt(((x[:,None,:]-y[None,:,:])**2).sum(2))
    return float((dist.min(0).mean()+dist.min(1).mean())/2)

def err(a,b):
    return float(np.linalg.norm(a-b)/max(np.linalg.norm(b),1e-15))

if __name__ == "__main__":
    if "--pairs" in sys.argv:
        rows=[]
        for name in ["camera","target","enter","double","gloss"]:
            old={"double":"double0","gloss":"gloss0"}.get(name,"base")
            render(old,44,64,True,runs=3)[0].astype("<f4").tofile(root/"prev.raw")
            for spp in ([16,64] if name=="camera" else [16]):
                img,used,_,t=render(name,45,spp,True,4,2,old,51)
                data=json.loads((root/"test.pfm.json").read_text())
                full=np.array(data["baseline_ms"])
                assert full.shape==t.shape
                if spp==16:
                    assert np.array_equal(img,read_pfm(root/f"{name}-rank2.pfm"))
                print(name,spp, np.median(full,0), np.median(t,0), (t<full).sum(0),flush=True)
                rows.append(dict(name=name,spp=spp,full=full.tolist(),reuse=t.tolist()))
        (root/"pairs.json").write_text(json.dumps(rows,indent=2)+"\n")
        sys.exit()

    rows=[]
    rng=random.Random(643)
    for case,name,old in [("still","base","base"),("camera","camera","base"),("target","target","base"),
                          ("enter","enter","base"),("exit","base","enter"),
                          ("gloss","gloss","gloss0"),("double","double","double0")]:
        prev=render(old,44,64,True,runs=3)[0]
        prev.astype("<f4").tofile(root/"prev.raw")
        prevRef=read_pfm(root/(old+"-mi.pfm"))
        ref=read_pfm(root/(name+"-mi.pfm"))
        ball,cube=masks(name)
        region=ball|cube
        if case in ("enter","exit"):
            print("blocker moves",case)

        options=[("iid",False,0,3),("full",True,0,3),("surface",True,1,3),
                 ("target3d",True,2,3),("shape",True,3,3),("rank2",True,3,2),("rank2_iid",False,3,2)]
        if N!=96:
            options=[(key,st,4 if key.startswith("rank2") else m,c) for key,st,m,c in options]
            options.append(("guard",True,4,3))
        rng.shuffle(options)
        results={k:render(name,45,16,strata,m,c,old) for k,strata,m,c in options}
        for key,strata,m,c in options:
            img,used,rays,t=results[key]
            base,_,total,_=results["full" if strata else "iid"]
            assert np.isfinite(img).all() and np.array_equal(img[~used],base[~used])
            if name=="gloss": assert not used.any()
            if key=="rank2": assert np.allclose(img,results["guard" if N!=96 else "shape"][0],atol=2e-5)
            write_pfm(root/f"{case}-{key}.pfm",img)
            rows.append(dict(case=case,method=key,full=err(img,ref),mirror=err(img[region],ref[region]),
                vs_full=err(img,base),edge_px=edge_error(img,ref),
                temporal_rmse=float(np.sqrt(np.mean(((img-prev)-(ref-prevRef))**2))),
                accepted=int(used.sum()),sphere=int((ball&used).sum()),cube=int((cube&used).sum()),
                region=int(region.sum()),history_bytes=N*N*c*4 if m else 0,
                bounces=rays,base_bounces=total,median=np.median(t,axis=0).tolist(),
                p95=np.percentile(t,95,axis=0).tolist(),samples=t.tolist()))
        print(case,[(x["method"],x["accepted"],round(x["full"],4)) for x in rows[-7:]],flush=True)
        (root/("pilot.json" if N==96 else "results.json")).write_text(json.dumps(rows,indent=2)+"\n")
