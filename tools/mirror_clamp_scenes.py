"""Mitsuba and DXR inputs for the history clamp experiments. No downloaded scenes."""
import json
import numpy as np
import bench_reflection as mirror

root=mirror.root/"clamp"
root.mkdir(exist_ok=True)
mirror.root=root
# Reference geometry is regenerated with the same pose as the GPU input.
mirror.frames.update(dim=(0,0,3.),bright=(0,0,3.),middle=(0,0,1.02))
for j in range(1,9):
    mirror.frames[f"drift{j}"]=(.012*j,.025*j,3.-.30*j)
poses=("base","camera","target","enter","dim","bright","middle",*(f"drift{i}" for i in range(1,9)))
original=mirror.make

def scene(name):
    path=original(name)
    if name in ("dim","bright"):
        scale={"dim":.78,"bright":1.22}[name]
        lines=[]
        for line in path.read_text().splitlines():
            fields=line.split()
            if fields[0]=="material" and fields[1] in ("a","b","line"):
                line=" ".join(fields[:3]+[f"{float(v)*scale:.10g}" for v in fields[3:]])
            lines.append(line)
        path.write_text("\n".join(lines)+"\n")
    return path

mirror.make=scene

def reference(name):
    data=np.load(root/f"{name}-refs.npz")
    if str(data["scene"])!=scene(name).read_text():
        raise ValueError("scene mismatch")
    return data["images"].astype(float).mean(axis=0)

if __name__=="__main__":
    records={}
    for name in poses:
        path=scene(name)
        file=root/f"{name}-refs.npz"
        if not file.exists():
            model=mirror.mitsuba_scene(mirror.read_scene(path),mirror.mi,5)
            images=np.stack([np.array(mirror.mi.render(model,seed=s,spp=2048)) for s in (4711,9811)])
            assert np.isfinite(images).all()
            np.savez_compressed(file,scene=path.read_text(),images=images)
        ref=reference(name)
        a,b=np.load(file)["images"].astype(float)
        records[name]=dict(pose=mirror.frames[name],version=mirror.mi.__version__,
                           mse_floor=np.mean((a-b)**2)/4,energy=np.mean(ref**2),spp=2048,seeds=[4711,9811])
        (root/"references.json").write_text(json.dumps(records,indent=1)+"\n")
        print(name,records[name]["mse_floor"],flush=True)
