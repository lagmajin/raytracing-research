"""Preserve the sampled directly visible emission while filtering the residual."""
import json, os, random, statistics, subprocess, time
import numpy as np
from bench_oidn import OIDN, SIZE, SPPS, SEEDS, THREADS, prepare, references, quality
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
    guides=os.environ.get("OIDN_GUIDES_EXE","build/oidn_guides.exe")
    subprocess.run([guides,str(scene),str(albedo),str(normal)],check=True,stdout=subprocess.DEVNULL)
    emission_exe=os.environ.get("OIDN_EMISSION_EXE","build/oidn_emission.exe")
    env=os.environ.copy()
    env["PATH"]=str(OIDN.resolve())+os.pathsep+env.get("PATH","")
    env["OIDN_NUM_THREADS"]=str(THREADS)
    env["OIDN_SET_AFFINITY"]="0"
    rows=[]
    for spp in SPPS:
        for seed in SEEDS:
            raw=read_pfm(folder/f"{spp}-{seed}.pfm")
            emission_file=folder/"emission.raw"
            t=time.perf_counter()
            subprocess.run([emission_exe,str(scene),str(spp),str(seed),str(emission_file)],
                           check=True,stdout=subprocess.DEVNULL)
            emission_ms=(time.perf_counter()-t)*1000
            emission=np.fromfile(emission_file,"<f4").reshape(raw.shape).astype(float)
            min_residual=float(np.min(raw-emission))
            if min_residual < -1e-5:
                raise AssertionError((name,spp,seed,min_residual))
            residual=np.maximum(raw-emission,0)
            inp,out=folder/"residual.raw",folder/"residual-denoised.raw"
            residual.astype("<f4").tofile(inp)
            modes=[False,True]
            random.Random(seed+spp).shuffle(modes)
            for guided in modes:
                args=["out/oidn_probe.exe",str(inp),str(out),str(SIZE),str(SIZE),str(THREADS),"3"]
                if guided: args += [str(albedo),str(normal),"1"]
                data=json.loads(subprocess.check_output(args,env=env,text=True))
                den=np.fromfile(out,"<f4").reshape(raw.shape).astype(float)+emission
                assert np.isfinite(den).all()
                rows.append(dict(scene=name,spp=spp,seed=seed,guided=guided,
                                 emission_process_ms=emission_ms,min_residual=min_residual,
                                 oidn=data,quality=quality(den,a,b,edge)))
        for guided in (False,True):
            g=[r for r in rows if r["spp"]==spp and r["guided"]==guided]
            print(name,spp,"guided",guided,"corrected MSE",
                  round(statistics.median(r["quality"]["corrected_mse"] for r in g),7),flush=True)
    (folder/"emission-results.json").write_text(json.dumps(rows,indent=1)+"\n",encoding="utf-8")

if __name__=="__main__":
    for name in ("cornell","many_lights","rough"): run(name)
