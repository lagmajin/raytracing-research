"""Certified shadow bypass. Compare actual images, not only ray counts."""
from bench_light36 import root,scene,cpu_flags,np,json,subprocess
from bench_coverage36 import methods,seeds
from reference import read_pfm
import random
rows=[]
out=root/"clear.pfm"
def draw(device,method,seed,*extra):
    spp=4 if method=="quarter" else 16
    cmd=["build/rt_render" if device=="cpu" else "build/rt_dxr",scene,out,str(spp),str(seed),"6"]
    if device=="cpu": cmd+=cpu_flags
    subprocess.run([*cmd,*methods[method].split(),*extra],check=True,stdout=subprocess.DEVNULL)
    return read_pfm(out),json.loads((root/"clear.pfm.json").read_text())

for seed in seeds[:5]:
    for method in ("gridCV","joint","quarter"):
        for device in ("cpu","gpu"):
            original=np.load(root/f"coverage-{device}-{method}-{seed}.npy")
            def checked(*args):
                x,m=draw(device,method,seed,*args)
                np.testing.assert_array_equal(x,original)
                return m
            audit=checked("--audit-clear")
            if device=="cpu":
                order=[False,True]
                random.Random(seed+len(method)).shuffle(order)
                r={k:checked("--resident","7",*(["--clear-segments"] if k else [])) for k in order}
                fast=r[True]
                pairs=[("cpu",r[True]["resident_ms"],r[False]["resident_ms"],0)]
            else:
                fast=checked("--clear-segments")
                pairs=[]
                for heap in (["upload","device"] if seed%3 else ["device","upload"]):
                    m=checked("--clear-segments","--resident","31","--no-stats","--paired-transport","clear",
                              *(["--device-lights"] if heap=="device" else []))
                    pairs.append((heap,*[np.array(m[k])[:,0].tolist() for k in ("resident_ms","baseline_ms")],
                                  m["device_light_bytes"]))
            assert fast["shadow_rays"]<audit["shadow_rays"] and fast["bounce_rays"]==audit["bounce_rays"]
            if device=="cpu": assert fast["certified"]==audit["shadow_rays"]-fast["shadow_rays"]
            for heap,t,b,dev_bytes in pairs:
                rows.append(dict(method=method,device=device,heap=heap,seed=seed,ms=t,control=b,
                    bounce=fast["bounce_rays"],shadow=fast["shadow_rays"],before=audit["shadow_rays"],
                    table=fast["clear_bytes"],device_bytes=dev_bytes,setup_ms=fast.get("clear_ms")))
        print(method,seed,flush=True)
        (root/"clear.json").write_text(json.dumps(rows,indent=1)+"\n")
for method in ("gridCV","joint","quarter"):
    for heap in ("cpu","upload","device"):
        g=[r for r in rows if r["heap"]==heap and r["method"]==method]
        t,b=[np.array([r[k] for r in g]) for k in ("ms","control")]
        print(method,heap,*np.round([np.median(b),np.median(t),
              np.median(t/b) if heap!="cpu" else np.median(np.median(t,1)/np.median(b,1)),
              *[np.mean([r[k] for r in g]) for k in ("before","shadow")]],5))
