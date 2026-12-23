"""Sustained output/MAD proxies and primary-ray controls. No PFM timing."""
from pathlib import Path
import subprocess,json,random
from reference import read_pfm
import numpy as np

root=Path("out/probe")
root.mkdir(parents=True,exist_ok=True)
rows=[]
def measure(name,n,spp,seed,probe):
    scene=root/"test.rt"
    scene.write_text(Path("scenes",name+".rt").read_text().replace("size 64 64",f"size {n} {n}"))
    out=root/"out.pfm"
    subprocess.run(["build/rt_dxr",scene,out,str(spp),str(seed),"6","--camera-strata",
                    "--no-stats","--resident","19","--probe",str(probe)],check=True,stdout=subprocess.DEVNULL)
    m=json.loads(Path(str(out)+".json").read_text())
    samples=np.asarray(m["resident_ms"])[:,0]
    assert m["probe"]==probe and len(samples)==19 and np.all(samples>0)
    img=read_pfm(out)
    assert np.isfinite(img).all() and img.max()>0
    if probe==1:
        a=np.array([n-1,n-1,1.])*.0001
        v=np.stack([a+i*.125 for i in range(4)])
        for _ in range(spp):
            v=v*np.array([.99991,.99993,.99995,.99997])[:,None]+np.array([.00011,.00013,.00015,.00017])[:,None]
        np.testing.assert_allclose(img[-1,-1],v.sum(0),rtol=1e-4)
    rows.append(dict(name=name,size=n,spp=spp,seed=seed,probe=probe,ms=samples.tolist(),
                     mean=float(img.mean()),adapter=m["adapter"]))
    (root/"data.json").write_text(json.dumps(rows,indent=1)+"\n")
    return float(np.median(samples))

for n in (2048,1024):
    for k in (1,512,16,64,128):
        t=measure("cornell",n,k,107,1)
        print(n,k,round(t,5),round(n*n*16/t/1e6,2),round(n*n*32*k/t/1e9,3),flush=True)
for name in ("cornell","many_lights","specular"):
    for seed in (107,239,419):
        modes=[2,3,4,0]
        random.Random(seed).shuffle(modes)
        print(name,seed,{p:round(measure(name,512,16,seed,p),5) for p in modes},flush=True)
