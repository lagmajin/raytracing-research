"""Count rays per visited BVH8 leaf in consecutive packets, no timing."""
import json, subprocess
import numpy as np
from bench_ray_stream import inputs, classes, root, build, seeds
from bench_embree_large import terrain

def run():
    folder=root/"leaves"
    folder.mkdir(exist_ok=True)
    examples=inputs()
    for name in ("many_lights","grid","layers","mesh","terrain"):
        if name=="terrain":
            path=terrain(224)
        else:
            path=folder/(name+".rt")
            path.write_text(examples[name])
        for spp in (2,8):
            rows=[]
            target=folder/f"{name}-{spp}.json"
            for seed in seeds:
                file=folder/"single.json"
                subprocess.run([build/"rt_ray_stream",path,file,str(seed),str(spp),"1",
                    "grid" if name in ("many_lights","terrain") else "power","leaves"],check=True)
                r=json.loads(file.read_text())
                assert r["seed"]==seed and r["spp"]==spp
                for kind in classes:
                    for width in (4,8):
                        a,b=(np.array(r[kind][k+str(width)]) for k in ("all","sphere"))
                        assert np.all(a>=b) and np.dot(a,np.arange(1,width+1))==r[kind]["visits"]
                rows.append(r)
            target.write_text(json.dumps(rows,indent=1)+"\n")
            for subset in ("all","sphere"):
                results=[]
                for kind in classes:
                    for width in (4,8):
                        h=np.sum([r[kind][subset+str(width)] for r in rows],axis=0)
                        occ=np.dot(h,np.arange(1,width+1))/(width*h.sum()) if h.sum() else 0
                        results.append(round(float(occ),4))
                print(name,spp,subset,*results,flush=True)

if __name__=="__main__":
    run()
