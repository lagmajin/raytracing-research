"""Measure DXC invocation wall time separately from rendering and PSO setup."""
from pathlib import Path
import time, subprocess, json, random
cache=Path("build/CMakeCache.txt").read_text().splitlines()
dxc=next(x.split("=",1)[1] for x in cache if x.startswith("DXC_EXECUTABLE:FILEPATH="))
root=Path("out/transport")
root.mkdir(parents=True,exist_ok=True)
rows=[]
rng=random.Random(893)
for i in range(6):
    for fast in rng.sample([True,False],2):
        name="fast_surface" if fast else "pathtrace"
        out=root/(name+".dxil")
        cmd=[dxc,"-T","cs_6_5","-E","main","-O3"]
        if fast: cmd+=["-D","RT_FAST_SURFACE=1"]
        t=time.perf_counter()
        subprocess.run(cmd+["-Fo",out,Path("shaders/pathtrace.hlsl").resolve()],check=True)
        ms=(time.perf_counter()-t)*1000
        if i:rows.append(dict(fast=fast,ms=ms,bytes=out.stat().st_size))
(root/"compile.json").write_text(json.dumps(rows,indent=2)+"\n")
