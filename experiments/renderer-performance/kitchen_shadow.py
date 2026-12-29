"""Paired DXR resident timings. Drop two warmup frames per launch."""
import hashlib, json, subprocess, sys, tempfile
from pathlib import Path
from statistics import median

exe,scene=map(Path,sys.argv[1:3])
size=int(sys.argv[3]) if len(sys.argv)>3 else 0
frames=31 if size else 17
with tempfile.TemporaryDirectory() as folder:
    image=Path(folder)/"sample.pfm"
    if size:
        import re
        source=scene.read_text()
        scene=Path(folder)/scene.name
        source,n=re.subn(r"(?m)^size .*",f"size {size} {size}",source)
        if n!=1:
            raise ValueError("Expected one size directive")
        scene.write_text(source)
    for seed in (101,202,303):
        ref=None
        for eager in ((0,1,1,0) if seed!=202 else (1,0,0,1)):
            cmd=[exe,scene,image,"32",str(seed),"6","--static-no-stats" if size else "--compact-mesh","--no-stats","--resident",str(frames)]
            if eager:
                cmd.append("--eager-shadows")
            subprocess.run(cmd,check=True,stdout=subprocess.DEVNULL)
            d=json.loads(image.with_suffix(".pfm.json").read_text())
            times=[v[0] for v in d["resident_ms"][2:]]
            digest=hashlib.sha256(image.read_bytes()).hexdigest()
            if ref is None:
                ref=digest
            if digest!=ref or len(times)!=frames-2:
                raise ValueError((seed,eager,digest,ref,len(times)))
            print(json.dumps(dict(scene=scene.name,size=size,seed=seed,eager=eager,dispatch_ms=times,median=median(times),
                                  sha256=digest,as_ms=d["gpu_as_build_ms"])),flush=True)
