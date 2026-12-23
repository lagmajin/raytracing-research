"""Run after bench_formula.py and bench_bvh15.py --eight --layers."""
import json,random,subprocess
from pathlib import Path
import numpy as np
from reference import read_pfm
rows=[]
root=Path("out/formula")
for scene in ("vndf","glass","layers"):
    path=(root if scene!="layers" else Path("out/bvh8/layers"))/(scene+".rt")
    for seed in (107,239,419,593,787):
        def frame(args):
            f=root/"cpu.pfm"
            subprocess.run(["build/rt_render",path,f,"9",str(seed),"6","--camera-strata",*args],
                           check=True,stdout=subprocess.DEVNULL)
            return read_pfm(f),json.loads(Path(str(f)+".json").read_text())
        ref,_=frame([])
        opts=[(a,b) for a in range(2) for b in range(2)]
        random.Random(seed).shuffle(opts)
        for wide,fold in opts:
            args=(["--sah","--avx2","--near-first"] if wide else [])+(["--fold"] if fold else [])
            x,m=frame(args)
            delta=float(np.linalg.norm(x-ref)/np.linalg.norm(ref))
            assert delta<1e-6 and m["fold"]==fold
            rows.append(dict(scene=scene,seed=seed,wide=wide,fold=fold,ms=m["render_ms"],delta=delta))
    for a,b in sorted(opts):
        g=[r for r in rows if (r["scene"],r["wide"],r["fold"])==(scene,a,b)]
        print(scene,a,b,np.median([r["ms"] for r in g]),max(r["delta"] for r in g))
(root/"cpu.json").write_text(json.dumps(rows,indent=1)+"\n")
