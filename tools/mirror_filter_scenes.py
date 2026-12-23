"""High-spp matching references for resident, moving mirror experiments."""
import numpy as np
import os
import bench_reflection as scene_model
from bench_reflection import make,mi
N=int(os.environ.get("MIRROR_SIZE","192"))
if N not in (192,448):
    raise ValueError("use 192 or 448")
base_root=scene_model.root/("high" if N==448 else ".")
base_root.mkdir(exist_ok=True)
from reference import read_scene,mitsuba_scene
import json

root=base_root/"filter"
root.mkdir(exist_ok=True)
phase=np.arange(24)*np.pi/12
positions=np.stack([.105*np.sin(phase),.065*np.sin(phase*2)],axis=1)
def make_base():
    original=scene_model.root,scene_model.N
    try:
        scene_model.root,scene_model.N=base_root,N
        return make("base")
    finally:
        scene_model.root,scene_model.N=original
base=make_base()
poses=root/"poses.txt"
np.savetxt(poses,positions,fmt="%.9g")

def scene(i):
    x,d=positions[i]
    text=base.read_text().replace("camera 0 0 3.4 0 0 0",f"camera {x} 0 3.4 {x} 0 0")
    text=text.replace("mirror -.58 0 0",f"mirror {-.58+d} 0 0")
    path=root/f"pose{i}.rt"
    path.write_text(text)
    return path

def load(i):
    with np.load(root/f"ref{i}.npz") as data:
        assert str(data["scene"])==scene(i).read_text()
        return data["images"].astype(float)

if __name__=="__main__":
    rows=[]
    for i in range(len(positions)):
        file=root/f"ref{i}.npz"
        path=scene(i)
        if not file.exists():
            model=mitsuba_scene(read_scene(path),mi,5)
            images=np.stack([np.array(mi.render(model,spp=2048,seed=seed+i)) for seed in (5141,7781)])
            assert np.isfinite(images).all() and images.shape==(2,N,N,3)
            np.savez_compressed(file,scene=path.read_text(),images=images)
        a,b=load(i)
        rows.append(dict(frame=i,x=positions[i,0],sphere=positions[i,1],
            floor=np.mean((a-b)**2)/4,energy=np.mean(((a+b)/2)**2)))
        (root/"refs.json").write_text(json.dumps(rows,indent=1)+"\n")
        print(i,rows[-1]["floor"],flush=True)
