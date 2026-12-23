"""Profile build and tracing on one 36-light scene with increasing floor detail."""
from pathlib import Path
import numpy as np
from bench_embree import engines, root, base, compare, seeds, cpu_flags

def terrain(n):
    base_scene=Path("scenes/many_lights.rt").read_text()
    path=root/f"terrain-{n}.rt"
    x,z=np.meshgrid(np.linspace(-3.8,3.8,n+1),np.linspace(3.8,-3.8,n+1))
    y=.065*np.sin(4*x+z)*np.cos(5*z)+.025*np.sin(9*x-3*z)
    grid=np.round(np.stack((x,y,z),axis=-1)*2**18)/2**18
    a,b,c,d=(p.reshape(-1,3) for p in (grid[:-1,:-1],grid[:-1,1:],grid[1:,:-1],grid[1:,1:]))
    triangles=np.vstack((np.hstack((a,b-a,c-a)),np.hstack((d,c-d,b-d))))
    with path.open("w") as f:
        for line in base_scene.splitlines():
            if line.startswith("quad floor "):
                np.savetxt(f,triangles,fmt="triangle floor "+" ".join(["%.17g"]*9))
            else:
                print(line,file=f)
    return path

def bench(n):
    options=["--embree-only","--embree-emitters","plane"]
    methods={"bvh8":("bvh8",base,8)}
    for k in (4,8,32):
        key=f"bins{k}"
        engines[key]=("rt_render",[*cpu_flags,"--sah-bins",str(k)])
        methods[key]=(key,base,8)
    for key in ("single","packet","exact"):
        flags=options.copy()
        if key!="single":
            flags+=["--primary-packet","8","--shadow-packet","8"]
        if key=="exact":
            flags+=["--embree-mode","refine"]
        engines[key]=("rt_embree",flags)
        methods[key]=(key,base,8)
    compare(f"terrain-{n}",terrain(n),base,trials=seeds,repeats=7,
            ref_spp=1024,variants=methods,batch_triangles=True)

if __name__=="__main__":
    for n in (24,96,224):
        bench(n)
