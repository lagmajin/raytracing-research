"""Split off the lower two thirds to avoid bright emitter edges dominating L2."""
from pathlib import Path
import numpy as np
import json

for tag in ("curve","shift","twelve"):
    folder=Path("out/light36")
    if tag=="shift": folder/=tag
    prefix="mi-" if tag!="shift" else "mi-1024-"
    ref=np.mean([np.load(folder/f"{prefix}{s}.npy").astype(float) for s in (632,914)],0)
    y=(len(ref)+2)//3
    r=json.loads((folder/(tag+".json")).read_text())
    data=[]
    for method in sorted(set(x["method"] for x in r)):
        for d in ("cpu","gpu"):
            rows=[x for x in r if x["method"]==method and x["device"]==d]
            ims=np.stack([np.load(folder/f"{tag}-{d}-{method}-{x['seed']}.npy") for x in rows])
            error=(ims-ref)[:,y:]
            l2=np.linalg.norm(error.reshape(len(rows),-1),axis=1)/np.linalg.norm(ref[y:])
            data.append(dict(device=d,method=method,first_row=y,relative_l2=l2.tolist(),
                             mse=float(np.mean(error**2)),variance=float(ims[:,y:].var(axis=0,ddof=1).mean())))
            print(tag,d,method,*np.round([100*l2.mean(),100*l2.max(),np.mean(error**2)],5))
    (folder/(tag+"-lower.json")).write_text(json.dumps(data,indent=1)+"\n")
