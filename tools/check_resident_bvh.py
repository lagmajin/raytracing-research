"""Compare the exact resident output with brute force, Mitsuba and DXR."""
from bench_faces import mesh
from bench_sphere4 import scenes,Path,read_pfm,read_scene,mitsuba_scene,mi,json,np,subprocess
mi.set_variant("scalar_rgb")
root=Path("out/resident_bvh")
root.mkdir(exist_ok=True,parents=True)
inputs=dict(**scenes(),mesh=mesh(),many=Path("scenes/many_lights.rt").read_text(),
            glass=Path("scenes/specular.rt").read_text())
rows=[]
for name in ("many","glass","room","layers","grid","mesh"):
    scene=root/(name+".rt")
    text=inputs[name]
    if scene.exists() and scene.read_text()!=text:
        raise ValueError(f"scene differs from benchmark: {scene}")
    scene.write_text(text)
    out=root/"verified.pfm"
    ref=np.array(mi.render(mitsuba_scene(read_scene(scene),mi,5),spp=1024,seed=3089))
    for seed in (61,79,107):
        def draw(binary,*flags):
            subprocess.run(["build/"+binary,scene,out,"4",str(seed),"5","--camera-strata",*flags],
                           check=True,stdout=subprocess.DEVNULL)
            return read_pfm(out)
        optimized=draw("rt_render","--resident-bvh","4")
        if seed==61: assert np.array_equal(optimized,draw("rt_render","--brute"))
        err=lambda x:float(np.linalg.norm(x-ref)/np.linalg.norm(ref))
        row=dict(scene=name,seed=seed,cpu=err(optimized))
        gpu=draw("rt_dxr","--resident","3")
        row.update(gpu=err(gpu))
        rows.append(row)
    print(name,rows[-1],flush=True)
    (root/"reference.json").write_text(json.dumps(rows,indent=1)+"\n")
