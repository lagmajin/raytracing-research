"""Run after hetero_refs.py. Only the column test reads NanoVDB directly."""
import json,subprocess
from pathlib import Path
import numpy as np
from reference import read_pfm
p=Path("out/hetero")
rows=[]
for name in ("cloud","dense"):
    src=p/(name+".bin")
    dst=p/(name+"-nano.bin")
    stats=np.loadtxt(subprocess.check_output(["out/nanocol",src,dst]).splitlines())
    assert stats.shape==(13,6) and src.read_bytes()==dst.read_bytes()
    ref=sum(read_pfm(p/f"{name}-{s}.pfm") for s in (6123,7432))/2
    errors=[]
    for seed in (901,902,903):
        imgs=[]
        for path in (src,dst):
            pfm=p/"nano.pfm"
            subprocess.run(["build/rt_render","scenes/fog.rt",pfm,"64",str(seed),"8",
                            "--density-grid",path],check=True,stdout=subprocess.DEVNULL)
            imgs.append(read_pfm(pfm))
        np.testing.assert_array_equal(*imgs)
        errors.append(np.mean((imgs[1]-ref)**2))
    rows.append(dict(scene=name,dense=src.stat().st_size,active=int(np.count_nonzero(np.fromfile(src,"<f4"))),
                     mse=errors,columns="bytes build_ms pack_ms dense_ms nano_ms unpack_ms",samples=stats.tolist()))
    print(name,rows[-1]["active"],np.median(stats,axis=0),np.mean(errors))
(p/"nano.json").write_text(json.dumps(rows,indent=1,allow_nan=False)+"\n")
