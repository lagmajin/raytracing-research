"""Same-tree balanced crossover. No launch or scene-building time."""
from bench_faces import mesh
from bench_sphere4 import scenes,Path,np,json,subprocess

def report(rows):
    for name in dict.fromkeys(r["scene"] for r in rows):
        group=[r for r in rows if r["scene"]==name]
        t=np.array([r["samples"] for r in group]).reshape(-1,4,2)
        assert np.all(np.sort(t[:,:,0])==np.arange(4))
        t=np.take_along_axis(t[:,:,1],np.argsort(t[:,:,0]),axis=1)
        ratios=t/t[:,0,None]
        print(name,len(t),np.round(np.median(t,axis=0),3),
              np.round(np.median(ratios,axis=0),4),
              np.round(np.percentile(ratios[:,3],[5,95]),4),
              (ratios<1).sum(0),flush=True)

if __name__=="__main__":
    root=Path("out/resident_bvh")
    root.mkdir(parents=True,exist_ok=True)
    inputs=dict(**scenes(),mesh=mesh(),many=Path("scenes/many_lights.rt").read_text(),
                glass=Path("scenes/specular.rt").read_text())
    rows=[]
    for seed in (61,79,107):
        for name,text in inputs.items():
            scene=root/(name+".rt")
            scene.write_text(text)
            out=root/"f.pfm"
            subprocess.run(["build/rt_render",scene,out,"4",str(seed),"5","--camera-strata",
                            "--resident-bvh","16"],check=True,stdout=subprocess.DEVNULL)
            m=json.loads(Path(str(out)+".json").read_text())
            assert m["avx2"] and m["compact8"] and len(m["resident_bvh_ms"])==64
            rows.append(dict(scene=name,seed=seed,samples=m["resident_bvh_ms"],
                     nodes=m["packed_count"],boxes=m["box_tests"],packets=m["sphere_packets"]))
        (root/"samples.json").write_text(json.dumps(rows,indent=1)+"\n")
        report(rows)
