"""Single-thread CPU traversal. Measurements come from rt_render's inner steady clock."""
from pathlib import Path
import json,random,subprocess
import numpy as np
import mitsuba as mi
from reference import read_scene,mitsuba_scene,read_pfm
from make_lights import make_scene

mi.set_variant("scalar_rgb")
root=Path("out/bvh15")
root.mkdir(parents=True,exist_ok=True)
room=Path("scenes/cornell.rt").read_text()
grid="\n".join(l for l in room.splitlines() if not l.startswith("sphere "))+"\n"
for i in range(30):
    for j in range(30):
        grid+=f"sphere blue {-.928+i*.064:.6f} .03 {-.928+j*.064:.6f} .03\n"
variants={"median":[],"quant":["--quantized-bvh"],"sah":["--sah"],
          "sahQ":["--sah","--quantized-bvh"],"wide":["--wide"],
          "sah4":["--sah","--wide"],"simd":["--simd"],"sah4s":["--sah","--simd"]}
rows=[]
for name,text in (("room",room),("lights",make_scene(14,"occluded")),("grid",grid)):
    path=root/(name+".rt")
    path.write_text(text)
    model=mitsuba_scene(read_scene(path),mi,5)
    ref=np.array(mi.render(model,spp=1024,seed=3089))
    def render(seed,flags):
        out=root/"image.pfm"
        subprocess.run(["build/rt_render",path,out,"4",str(seed),"5","--camera-strata",*flags],
                       stdout=subprocess.DEVNULL,check=True)
        return read_pfm(out),json.loads(Path(str(out)+".json").read_text())
    for seed in (61,79,107,121,149):
        initial,_=render(seed,["--brute"] if seed==61 else [])
        order=list(variants)
        random.Random(seed).shuffle(order)
        for method in order:
            img,s=render(seed,variants[method])
            assert np.array_equal(img,initial),(name,seed,method,abs(img-initial).max())
            rows.append(dict(scene=name,method=method,err=float(np.linalg.norm(img-ref)/np.linalg.norm(ref)),
                **{k:s[k] for k in ("seed","build_ms","render_ms","box_tests","primitive_tests",
                                     "node_count","bvh_active_bytes","simd")}))
    (root/"results.json").write_text(json.dumps(rows,indent=1)+"\n")
    for method in variants:
        g=[r for r in rows if r["scene"]==name and r["method"]==method]
        print(name,method,*[float(np.median([r[k] for r in g])) for k in
            ("build_ms","render_ms","box_tests","primitive_tests","node_count","bvh_active_bytes")],
            round(np.mean([r["err"] for r in g])*100,3),flush=True)
