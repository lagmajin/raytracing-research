"""Compare full-depth axial transmittance against Mitsuba gridvolume."""
import json,subprocess
from pathlib import Path
import mitsuba as mi
import numpy as np
mi.set_variant("scalar_rgb")
folder=Path("out/hetero")
rows=[]
def measure(name,mode,cap):
    src=folder/(name+".bin")
    dst=folder/(name+"-shared.bin")
    timing=np.loadtxt(subprocess.check_output(["out/nanoshare",src,dst,mode]).splitlines())
    assert timing.shape==(13,5) and src.read_bytes()==dst.read_bytes()
    field=np.fromfile(src,"<f4").reshape(33,33,33)
    volume=mi.load_dict(dict(type="gridvolume",grid=mi.VolumeGrid(field*.73),filter_type="trilinear"))
    ref=np.empty((32,32))
    it=mi.Interaction3f()
    for y,x in np.ndindex(ref.shape):
        total=0.
        stop=32 if cap==32 else (17*x+13*y)%(cap+1)
        if cap==33:
            stop=(17*x+13*y)%32
        for z in range(stop+1 if stop else 0):
            it.p=mi.Point3f((x+1)/33,(y+1)/33,(z+.5)/33)
            total+=volume.eval_1(it)*(.5 if z in (0,stop) else 1)
        if cap==33:
            f=(1+(x+3*y)%7)/8
            for z in (stop,stop+f):
                it.p=mi.Point3f((x+1)/33,(y+1)/33,(z+.5)/33)
                total+=.5*f*volume.eval_1(it)
        ref[y,x]=np.exp(-2.2*total/32)
    delta=np.fromfile(str(dst)+".T","<f8").reshape(ref.shape)-ref
    assert np.max(abs(delta))<1e-5
    rows.append(dict(mode=mode,scene=name,version=mi.__version__,max_error=np.max(abs(delta)),
                     mse=np.mean(delta**2),columns="dense_ms nano_ms shared_dense_ms shared_nano_ms max_difference",
                     trials=timing.tolist()))
    print(mode,name,np.median(timing,axis=0),rows[-1]["max_error"])
for scene in ("cloud","dense"):
    for mode,cap in [("--share",32),("--depth",31),("--short",1),("--fraction",33)]:
        measure(scene,mode,cap)
(folder/"fraction.json").write_text(json.dumps([r for r in rows if r["mode"]=="--fraction"],indent=1,allow_nan=False)+"\n")
rows=[r for r in rows if r["mode"]!="--fraction"]
(folder/"depth.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
(folder/"shared.json").write_text(json.dumps([r for r in rows if r["mode"]=="--share"],indent=1)+"\n")
