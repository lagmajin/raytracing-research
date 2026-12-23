"""Separate emitter geometry from the change in visibility masks."""
from bench_embree import root, compare, base, simple, engines, seeds
from bench_ray_stream import inputs, measure
import json

engines.update(plane=("rt_embree",["--embree-emitters","plane"]),
               split=("rt_embree",["--embree-emitters","split"]),
               refinedPlane=("rt_embree",["--embree-mode","refine","--embree-emitters","plane"]))

def plane():
    folder=root/"plane"
    folder.mkdir(exist_ok=True)
    for name,text in inputs().items():
        measure(name,text,folder,rounds=8,extra=("plane",))
        rows=json.loads((folder/(name+".json")).read_text())["summary"]
        print(name,[(r["engine"],r["extra"],r["miss"]) for r in rows if r["kind"]=="shadow"],flush=True)
    for name in ("many_lights","layers","grid","mesh"):
        opts=base if name=="many_lights" else simple
        methods={k:(k,opts,8) for k in ("bvh8","native","split","plane","refinedPlane")}
        compare("plane-"+name,folder/(name+".rt"),opts,trials=seeds,repeats=5,
                ref_spp=2048 if name=="many_lights" else 1024,variants=methods)

if __name__=="__main__":
    plane()
