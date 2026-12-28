"""Issue 88: storage vs decoded linear RGB error, unique albedo maps only."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"tools"))
from pfm import read_pfm

for room in ["bathroom","kitchen"]:
    d=Path("out/interiors")/room
    files={d/line.split(maxsplit=2)[2] for line in (d/(room+".rt")).read_text().splitlines()
           if line.startswith("albedo-map ")}
    count=outside=0
    errors=np.zeros(2)
    peak=np.zeros(2)
    for path in sorted(files):
        rgb=read_pfm(path,dtype=np.float32)
        if not np.isfinite(rgb).all():
            raise ValueError(path)
        count+=rgb.size
        outside+=np.count_nonzero((rgb<0)|(rgb>1))
        for i,decoded in enumerate((rgb.astype(np.float16).astype(np.float32),
                                    np.rint(np.clip(rgb,0,1)*255)/255)):
            e=decoded-rgb
            errors[i]+=np.sum(e*e,dtype=np.float64)
            peak[i]=max(peak[i],np.max(np.abs(e)))
    print(room,len(files),"maps, bytes FP32/FP16/UNORM8",count*4,count*2,count,
          "out of range",outside,"RMSE",np.sqrt(errors/count),"max",peak)
