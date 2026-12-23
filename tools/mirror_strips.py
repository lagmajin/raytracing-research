"""Analytic axis-aligned strips reflected in a planar mirror, plus Mitsuba."""
from pathlib import Path
import argparse,json,subprocess
import numpy as np
import mitsuba as mi
from reference import read_scene,mitsuba_scene
mi.set_variant("scalar_rgb")
folder=Path("out/reflection/strips")
folder.mkdir(parents=True,exist_ok=True)
N=192
pixel=(3.4+4.5)*2*np.tan(np.deg2rad(43/2))/N
widths=(.0625,.125,.25,.5)
offsets=(np.arange(24)+.37)/24
poses=folder/"poses.txt"
np.savetxt(poses,np.column_stack([offsets*pixel,np.zeros_like(offsets)]),fmt="%.12g")

def make():
    path=folder/"strips.rt"
    lines=[f"size {N} {N}","camera 0 0 3.4 0 0 0 0 1 0 43",
           "material mirror mirror 1 1 1","material white light 1 1 1",
           "sphere mirror 30 30 30 .2","quad mirror -3 -3 0 6 0 0 0 6 0"]
    for j,width in enumerate(widths):
        for col in range(16,177,10):
            x=(col-N/2+.75)*pixel
            y=(N/2-(j+1)*48)*pixel
            lines.append(f"quad white {x} {y} 4.5 0 {48*pixel} 0 {width*pixel} 0 0")
    path.write_text("\n".join(lines)+"\n")
    return path

def truth(phase):
    a=np.zeros((N,N))
    for j,width in enumerate(widths):
        for col in range(16,177,10):
            x=col+.75-phase
            i=np.arange(N)
            a[48*j:48*j+48]+=np.clip(np.minimum(i+1,x+width)-np.maximum(i,x),0,1)
    return a

def refs():
    path=make()
    rows=[]
    for i in (0,7,16,23):
        x=offsets[i]*pixel
        view=folder/f"view{i}.rt"
        view.write_text(path.read_text().replace("camera 0 0 3.4 0",f"camera {x} 0 3.4 {x}"))
        model=mitsuba_scene(read_scene(view),mi,5)
        ref=truth(offsets[i])
        a,b=[np.array(mi.render(model,spp=2048,seed=s+i))[...,0].astype(float) for s in (1021,2023)]
        est=(a+b)/2
        row=dict(frame=i,mse=np.mean((est-ref)**2),floor=np.mean((a-b)**2)/4,
                 flux=est.sum()/ref.sum())
        print(row,flush=True)
        assert row["mse"]<2e-5 and abs(row["flux"]-1)<.01
        rows.append(row)
    (folder/"refs.json").write_text(json.dumps(rows,indent=1)+"\n")

def measure(exe,trials,shear):
    path=make()
    raw=folder/"samples.raw"
    ref=np.stack([truth(t) for t in offsets])
    rows=[]
    for seed in range(92800,92800+32*trials,32):
        for m in ((0,27,28,29,30) if shear else (0,19,20,21,22,23,24,25,26,27)):
            subprocess.run([exe,path,raw,"16",str(seed),"5","--camera-strata",
                            "--stream",poses,"3",str(m)],check=True)
            a=np.fromfile(raw,"<f4").reshape(-1,N,N,4)
            assert np.isfinite(a).all()
            for j,width in enumerate(widths):
                region=np.s_[:,j*48+5:(j+1)*48-5,:]
                target=ref[region]
                img=a[...,0][region]
                mask=a[...,3][region]==3
                nonzero=target>0
                rows.append(dict(mode=m,seed=seed,width=width,mse=np.mean((img-target)**2),
                    flux=img.sum()/target.sum(),miss=int((nonzero&mask).sum()),lit=int(nonzero.sum()),
                    skipped=mask.mean(),empty=int((img.sum(axis=(1,2))==0).sum())))
        print(seed,flush=True)
        (folder/("strips-shear.json" if shear else "strips.json")).write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",default="build/rt_dxr")
    p.add_argument("--shear",action="store_true")
    p.add_argument("--refs",action="store_true")
    p.add_argument("--seeds",type=int,default=8)
    args=p.parse_args()
    if args.refs:
        refs()
    else:
        measure(args.exe,args.seeds,args.shear)
