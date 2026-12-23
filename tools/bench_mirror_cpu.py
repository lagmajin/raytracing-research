"""Matched primary-ray budgets on BVH8 and Embree. Each process warms twice."""
import argparse
import json
import random
import subprocess
from pathlib import Path

from mirror_filter_scenes import root,scene,load,N,np
from reference import read_pfm

flags={"bvh8":"--sah --avx2 --compact8 --near-auto --cache-faces --sphere4 full 3 --reciprocal",
       "embree":""}

def run(i,engine,spp,edge,seed,workers,repeats,reference):
    path=root/"cpu.pfm"
    exe="rt_embree" if engine=="embree" else "rt_render"
    args=[Path("build-embree")/exe,scene(i),path,str(spp),str(seed),"5","--camera-strata",
          "--workers",str(workers),"--resident",str(repeats),*flags[engine].split()]
    if edge:
        args+=["--edge-pilot",str(edge)]
    subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
    stats=json.loads(path.with_suffix(".pfm.json").read_text())
    image=read_pfm(path).astype(float)
    assert np.isfinite(image).all() and stats["edge_pilot"]==edge
    primary=stats["primary_rays"]
    if edge:
        assert (primary-N*N)%spp==0 and N*N<primary<=(spp+1)*N*N
    else:
        assert primary==spp*N*N
    t=stats["resident_ms"]
    assert len(t)==repeats and min(t)>0
    return image,dict(engine=engine,frame=i,seed=seed,spp=spp,neighbors=edge,workers=workers,
            mse=np.mean((image-reference)**2),primary=primary,bounce=stats["bounce_rays"],ms=t)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--workers",type=int,default=8)
    p.add_argument("--seeds",type=int,default=4)
    p.add_argument("--repeats",type=int,default=5)
    args=p.parse_args()
    configs=[(e,s,m) for e in flags for s,m in ((4,0),(9,0),(16,0),(16,4),(16,8))]
    rows=[]
    for frame in (0,3,10,17):
        ref=load(frame).mean(axis=0)
        for trial in range(args.seeds):
            seed=81200+trial*32+frame
            random.Random(seed).shuffle(configs)
            results={cfg:run(frame,*cfg,seed,args.workers,args.repeats,ref) for cfg in configs}
            for (e,s,m),(img,row) in results.items():
                diff=img-results["bvh8",s,m][0]
                row["versus_bvh8_max"]=float(abs(diff).max())
                row["changed"]=int(np.sum(np.max(abs(diff),axis=-1)>1e-5))
                row["vs_full"]=np.mean((img-results[e,16,0][0])**2)
                rows.append(row)
            print(seed,frame,len(rows),flush=True)
            (root/f"pilot-cpu-{args.workers}.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
