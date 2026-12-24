"""Compare clean/noisy auxiliary guides on the exact color-only benchmark images."""
import json, os, random, statistics, subprocess, time
import numpy as np
from bench_oidn import ROOT, OIDN, SIZE, SPPS, SEEDS, THREADS, prepare, references, quality
from reference import read_pfm

def run(name):
    scene,folder=prepare(name)
    a,b=references(scene,folder)
    ref=(a+b)*.5
    gradient=np.zeros(ref.shape[:2])
    gradient[1:]+=np.sum((ref[1:]-ref[:-1])**2,axis=2)
    gradient[:,1:]+=np.sum((ref[:,1:]-ref[:,:-1])**2,axis=2)
    edge=gradient>=np.quantile(gradient,.9)
    albedo,normal=folder/"albedo.raw",folder/"normal.raw"
    start=time.perf_counter()
    guides_exe=os.environ.get("OIDN_GUIDES_EXE","build/oidn_guides.exe")
    dims=subprocess.check_output([guides_exe,str(scene),str(albedo),str(normal)],text=True)
    guide_ms=(time.perf_counter()-start)*1000
    assert list(map(int,dims.split()))==[SIZE,SIZE]
    for path in (albedo,normal):
        guide=np.fromfile(path,"<f4")
        assert guide.size==SIZE*SIZE*3 and np.isfinite(guide).all()
    env=os.environ.copy()
    env["PATH"]=str(OIDN.resolve())+os.pathsep+env.get("PATH","")
    env["OIDN_NUM_THREADS"]=str(THREADS)
    env["OIDN_SET_AFFINITY"]="0"
    rows=[]
    for spp in SPPS:
        for seed in SEEDS:
            raw=read_pfm(folder/f"{spp}-{seed}.pfm")
            inp,out=folder/"guide-color.raw",folder/"guide-output.raw"
            raw.astype("<f4").tofile(inp)
            modes=[0,1]
            random.Random(seed+spp).shuffle(modes)
            for clean in modes:
                data=json.loads(subprocess.check_output(
                    ["out/oidn_probe.exe",str(inp),str(out),str(SIZE),str(SIZE),str(THREADS),"3",
                     str(albedo),str(normal),str(clean)],env=env,text=True))
                den=np.fromfile(out,"<f4").reshape(raw.shape).astype(float)
                assert np.isfinite(den).all()
                rows.append(dict(scene=name,spp=spp,seed=seed,clean_aux=bool(clean),
                                 guide_process_ms=guide_ms,oidn=data,quality=quality(den,a,b,edge)))
        for clean in (False,True):
            group=[r for r in rows if r["spp"]==spp and r["clean_aux"]==clean]
            print(name,spp,"clean",clean,"corrected MSE",
                  round(statistics.median(r["quality"]["corrected_mse"] for r in group),7),flush=True)
    (folder/"guides-results.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf-8")

if __name__=="__main__":
    for name in ("cornell","many_lights","rough"): run(name)
