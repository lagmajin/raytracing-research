"""Fixed-path CPU ablations, using the same scenes as bench_sphere4."""
from bench_sphere4 import scenes, Path, subprocess, json, np

def measure():
    root=Path("out/replay")
    root.mkdir(exist_ok=True,parents=True)
    rows=[]
    for name,text in scenes().items():
        scene=root/(name+".rt")
        scene.write_text(text)
        for seed in (61,79,107):
            for mode,flags in (("scalar",["--bvh8"]),("avx",["--avx2"])):
                args=[scene,root/"frame.pfm","4",str(seed),"5","--camera-strata","--sah",
                      "--near-auto","--compact8",*flags]
                def draw(binary):
                    subprocess.run(["build/"+binary,*args],check=True,stdout=subprocess.DEVNULL)
                    return args[1].read_bytes(),json.loads((root/"frame.pfm.json").read_text())
                frame,m=draw("rt_replay")
                control,c=draw("rt_render")
                assert frame==control and m["shapes"]==c["primitive_tests"]
                assert m["queries"]==sum(c[k] for k in ("primary_rays","bounce_rays","shadow_rays"))
                assert m["trace_samples"]==c["primary_rays"]
                rows.append(dict(scene=name,seed=seed,mode=mode,control=c["render_ms"],
                    queries=m["queries"],shapes=m["shapes"],trace_samples=m["trace_samples"],
                    samples=m["replay_ms"]))
    (root/"cpu.json").write_text(json.dumps(rows,indent=1)+"\n")
    for name in scenes():
        for mode in ("scalar","avx"):
            runs=[r for r in rows if r["scene"]==name and r["mode"]==mode]
            a,b,c,d=[np.median([v for r in runs for p,v in r["samples"] if p==i]) for i in (1,2,3,4)]
            print(name,mode,np.round([a,b,c,d,(a-b)/a,(b-c)/a,(c-d)/a,d/a,
                  a/((a+b)/2),a/b,
                  np.median([r["control"] for r in runs])],3))

if __name__=="__main__":
    measure()
