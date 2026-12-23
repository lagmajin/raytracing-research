"""Reflected 45 degree lines and the diagonal blind spots of correlated pilot phases."""
import argparse,json,subprocess
from mirror_strips import N,folder,offsets,poses,pixel,make,mi,mitsuba_scene,read_scene,np

# Width is in units of x+sign*y, so perpendicular width is width/sqrt(2).
width=.125
def scene(sign):
    path=folder/f"diag{sign}.rt"
    lines=make().read_text().splitlines()[:6]
    for col in range(-160,161,16):
        # Start at screen (col+.19,0) relative to image center then extend
        # +/-N along (sign,-1). Convert screen y (down) to world y (up).
        x=(col+.19-N*sign)*pixel
        y=-N*pixel
        lines.append(f"quad white {x} {y} 4.5 {sign*2*N*pixel} {2*N*pixel} 0 {width*pixel/2} {-sign*width*pixel/2} 0")
    path.write_text("\n".join(lines)+"\n")
    return path

def cdf(t):
    return .5*np.clip(t,0,1)**2+np.clip(t-1,0,1)-.5*np.clip(t-1,0,1)**2

def truth(sign,offset):
    y,x=np.mgrid[:N,:N]-N//2
    low=x+offset+sign*y+min(0,sign)
    result=np.zeros_like(low)
    for col in range(-160,161,16):
        z=col+.19-low
        result+=cdf(z+width)-cdf(z)
    return result

def check(sign):
    path=scene(sign)
    rows=[]
    for i in (0,16):
        x=offsets[i]*pixel
        view=folder/f"diag{sign}-{i}.rt"
        view.write_text(path.read_text().replace("camera 0 0 3.4 0",f"camera {x} 0 3.4 {x}"))
        model=mitsuba_scene(read_scene(view),mi,5)
        ref=truth(sign,offsets[i])
        a,b=[np.array(mi.render(model,spp=2048,seed=s+i))[...,0].astype(float) for s in (5001,7001)]
        est=(a+b)/2
        row=dict(frame=i,sign=sign,mse=np.mean((est-ref)**2),floor=np.mean((a-b)**2)/4,
                 flux=est.sum()/ref.sum())
        print(row,flush=True)
        assert row["mse"]<1e-5 and abs(row["flux"]-1)<.01
        rows.append(row)
    return rows

def compare(exe,trials,sign,four):
    path=scene(sign)
    raw=folder/"diag.raw"
    ref=np.stack([truth(sign,t) for t in offsets])[:,5:-5,5:-5]
    rows=[]
    for seed in range(94400,94400+trials*32,32):
        target=None
        for mode in ((0,29,31) if four else (0,20,21,26,27,28,29,30)):
            subprocess.run([exe,path,raw,"16",str(seed),"5","--camera-strata",
                            "--stream",poses,"3",str(mode)],check=True)
            a=np.fromfile(raw,"<f4").reshape(-1,N,N,4)[:,5:-5,5:-5]
            assert np.isfinite(a).all()
            img=a[...,0]
            skipped=a[...,3]==3
            if mode==0:
                target=img.copy()
            else:
                np.testing.assert_array_equal(img[~skipped],target[~skipped])
            rows.append(dict(seed=seed,mode=mode,sign=sign,flux=img.sum()/ref.sum(),
                mse=np.mean((img-ref)**2),empty=int((img.sum((1,2))==0).sum()),
                missed=int((skipped&(ref>1e-8)).sum()),active=int((ref>1e-8).sum()),
                vs16=float(abs(img-target).max())))
        print(seed,sign,flush=True)
    return rows

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",default="build/rt_dxr")
    p.add_argument("--four",action="store_true")
    p.add_argument("--refs",action="store_true")
    p.add_argument("--seeds",type=int,default=8)
    args=p.parse_args()
    rows=[]
    for sign in (-1,1):
        rows.extend(check(sign) if args.refs else compare(args.exe,args.seeds,sign,args.four))
    name="diagonal-refs" if args.refs else ("diagonal-four" if args.four else "diagonal")
    (folder/(name+".json")).write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
