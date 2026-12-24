"""Compare full-depth axial transmittance against Mitsuba gridvolume."""
import json,subprocess
from pathlib import Path
import mitsuba as mi
import numpy as np
mi.set_variant("scalar_rgb")
folder=Path("out/hetero")
rows=[]
for name in ("cloud","dense"):
    src=folder/(name+".bin")
    dst=folder/(name+"-shared.bin")
    timing=np.loadtxt(subprocess.check_output(["out/nanoshare",src,dst,"--share"]).splitlines())
    assert timing.shape==(13,5) and src.read_bytes()==dst.read_bytes()
    field=np.fromfile(src,"<f4").reshape(33,33,33)
    volume=mi.load_dict(dict(type="gridvolume",grid=mi.VolumeGrid(field*.73),filter_type="trilinear"))
    ref=np.empty((32,32))
    it=mi.Interaction3f()
    for y,x in np.ndindex(ref.shape):
        total=0.
        for z in range(33):
            it.p=mi.Point3f((x+1)/33,(y+1)/33,(z+.5)/33)
            total+=volume.eval_1(it)*(.5 if z in (0,32) else 1)
        ref[y,x]=np.exp(-2.2*total/32)
    delta=np.fromfile(str(dst)+".T","<f8").reshape(ref.shape)-ref
    assert np.max(abs(delta))<1e-5
    rows.append(dict(scene=name,version=mi.__version__,max_error=np.max(abs(delta)),
                     mse=np.mean(delta**2),columns="dense_ms nano_ms shared_dense_ms shared_nano_ms max_difference",
                     trials=timing.tolist()))
    print(name,np.median(timing,axis=0),rows[-1]["max_error"])
(folder/"shared.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
