"""Different strip angles at the same perpendicular width as the 45 degree test."""
import json,subprocess,argparse
from mirror_strips import N,folder,offsets,poses,pixel,make,mi,mitsuba_scene,read_scene,np

def case(a,b):
    # Infinite-band model on the interior. Extend geometry past the frame.
    q=a*a+b*b
    width=.125*np.sqrt(q/2)
    path=folder/f"angle{a}_{b}.rt"
    lines=make().read_text().splitlines()[:6]
    y,x=np.mgrid[:N,:N]-N//2
    low=a*x+b*y+min(0,b)
    def cdf(z):
        # Inclusion/exclusion for a*U+|b|*V, U,V uniform on [0,1].
        def pos(t): return np.maximum(t,0)**2
        z=np.clip(z,0,a+abs(b))
        return (pos(z)-pos(z-a)-pos(z-abs(b)))/(2*a*abs(b))
    ref=np.zeros((len(offsets),N,N))
    for col in range(-256,257,24):
        start=col+.327
        ox=(start/a-b*N)*pixel
        oy=-a*N*pixel
        lines.append(f"quad white {ox} {oy} 4.5 {2*b*N*pixel} {2*a*N*pixel} 0 {a*width*pixel/q} {-b*width*pixel/q} 0")
        z=start-low-a*offsets[:,None,None]
        ref+=cdf(z+width)-cdf(z)
    path.write_text("\n".join(lines)+"\n")
    return path,ref

def run(exe,a,b,seeds):
    path,ref=case(a,b)
    frame=11
    x=offsets[frame]*pixel
    view=folder/"angle-ref.rt"
    view.write_text(path.read_text().replace("camera 0 0 3.4 0",f"camera {x} 0 3.4 {x}"))
    model=mitsuba_scene(read_scene(view),mi,5)
    mi_ref=np.array(mi.render(model,spp=2048,seed=5801))[...,0]
    check=np.mean((mi_ref-ref[frame])**2)
    assert check<1e-5,check
    ref=ref[:,5:-5,5:-5]
    raw=folder/"angle.raw"
    rows=[]
    for seed in range(112100,112100+seeds*32,32):
        for m in (0,29,31):
            subprocess.run([exe,path,raw,"16",str(seed),"5","--camera-strata","--stream",poses,"3",str(m)],check=True)
            data=np.fromfile(raw,"<f4").reshape(-1,N,N,4)[:,5:-5,5:-5]
            im=data[...,0]
            skipped=data[...,3]==3
            if m==0: target=im.copy()
            np.testing.assert_array_equal(im[~skipped],target[~skipped])
            rows.append(dict(a=a,b=b,mode=m,seed=seed,reference=check,
                flux=im.sum()/ref.sum(),mse=np.mean((im-ref)**2),empty=int((im.sum((1,2))==0).sum()),
                miss=int((skipped&(ref>1e-8)).sum()),active=int((ref>1e-8).sum())))
        print(a,b,seed,flush=True)
    return rows

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--unseen",action="store_true")
    ap.add_argument("--exe",default="build/rt_dxr")
    ap.add_argument("--seeds",type=int,default=4)
    args=ap.parse_args()
    rows=[]
    normals=[(3,1),(3,-1),(3,2),(3,-2)] if args.unseen else [(2,1),(2,-1),(1,2),(1,-2)]
    name="unseen.json" if args.unseen else "angles.json"
    for a,b in normals:
        rows.extend(run(args.exe,a,b,args.seeds))
        (folder/name).write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
