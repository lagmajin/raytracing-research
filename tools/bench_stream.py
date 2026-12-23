"""Resident DXR motion, asynchronous readback and camera estimator comparison."""
from pathlib import Path
import json, random, subprocess, sys
import numpy as np
from bench_reflection import make, N, mi
from reference import read_scene, mitsuba_scene, read_pfm, write_pfm

root=Path("out/stream")
root.mkdir(exist_ok=True,parents=True)
base=make("base")
steps=np.arange(24)*np.pi/12
positions=np.stack([.105*np.sin(steps),.065*np.sin(steps*2)],axis=1)
poses=root/"poses.txt"
np.savetxt(poses,positions,fmt="%.9g")
def move(i):
    x,shift=positions[i]
    s=base.read_text().replace("camera 0 0 3.4 0 0 0",f"camera {x} 0 3.4 {x} 0 0")
    s=s.replace("mirror -.58 0 0",f"mirror {-.58+shift} 0 0")
    path=root/f"pose{i}.rt"
    path.write_text(s)
    return path

if "--refs" in sys.argv:
    for i in range(len(steps)):
        scene=mitsuba_scene(read_scene(move(i)),mi,5)
        img=np.array(mi.render(scene,spp=512,seed=407+i))
        write_pfm(root/f"ref{i}.pfm",img)
        print(i,float(img.mean()),flush=True)
    sys.exit()

ref=np.stack([read_pfm(root/f"ref{i}.pfm") for i in range(len(steps))])
def run(slots,hist,seed,spp=16,method="strata"):
    raw=root/"motion.raw"
    subprocess.run(["build/rt_dxr",base,raw,str(spp),str(seed),"5","--camera-"+method,
                    "--stream",poses,str(slots),str(int(hist))],check=True)
    r=json.loads(Path(str(raw)+".json").read_text())
    data=np.fromfile(raw,"<f4").reshape(len(steps),N,N,4)
    a=data[:,:,:,:3].astype(float)
    mask=data[:,:,:,3]==2
    assert np.isfinite(a).all() and not mask[::8].any()
    diff=a-ref
    r.update(seed=seed,method=method,spp=spp,full=float(np.linalg.norm(diff)/np.linalg.norm(ref)),
        temporal=float(np.sqrt(np.mean(np.diff(diff,axis=0)**2))),
        reused=mask.sum((1,2)).tolist(),per_frame=np.sqrt(np.mean(diff**2,(1,2,3))).tolist())
    print(slots,hist,seed,spp,method,round(r["wall_ms"]/len(a),4),round(r["full"],6),flush=True)
    return r,data

rng=random.Random(9317)
rows=[]
if "--combined" in sys.argv:
    for seed in (1051,1187,1277):
        opts=[(k,h) for k in ("strata","cmj","sobol") for h in [False,True]]
        rng.shuffle(opts)
        values={key:run(3,key[1],seed,16,key[0]) for key in opts}
        for k,h in opts:
            row,data=values[k,h]
            base_img=values[k,False][1][...,:3]
            valid=data[...,3]!=2
            assert np.array_equal(base_img[valid],data[...,:3][valid])
            row["against_full"]=float(np.linalg.norm(data[...,:3]-base_img)/np.linalg.norm(base_img))
            rows.append(row)
    (root/"combined.json").write_text(json.dumps(rows,indent=2)+"\n")
    sys.exit()
if "--sampling" not in sys.argv:
    for seed in (231,337,483):
        opts=[(s,h) for s in [1,3] for h in [False,True]]
        rng.shuffle(opts)
        records={(s,h):run(s,h,seed) for s,h in opts}
        for h in [False,True]:
            assert np.array_equal(records[1,h][1],records[3,h][1])
        full=records[1,False][1][...,:3]
        for (s,h),(r,img) in records.items():
            if h:
                fresh=img[...,3]!=2
                assert np.array_equal(img[...,:3][fresh],full[fresh])
                r["against_full"]=float(np.linalg.norm(img[...,:3]-full)/np.linalg.norm(full))
            rows.append(r)
        if seed==231:
            for i in [0,3,8,17]:
                file=root/"direct.pfm"
                subprocess.run(["build/rt_dxr",move(i),file,"16",str(seed+i),"5","--camera-strata"],
                               check=True,stdout=subprocess.DEVNULL)
                err=np.sqrt(np.mean((read_pfm(file)-full[i])**2))
                print("single",i,err,flush=True)
                assert err<.002
        (root/"motion.json").write_text(json.dumps(rows,indent=2)+"\n")
    sys.exit()

for seed in (631,817,913):
    options=[(spp,k) for spp in (4,16,64) for k in ("iid","pair","strata","mj","cmj","sobol")]
    rng.shuffle(options)
    for spp,k in options:
        row,data=run(3,False,seed,spp,k)
        assert row["camera_sampler"]==k
        rows.append(row)
    (root/"samplers.json").write_text(json.dumps(rows,indent=2)+"\n")
