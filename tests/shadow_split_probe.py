from pathlib import Path
import importlib.util
import random
import sys

path=Path(__file__).resolve().parents[1]/'experiments/game/shadow_split_probe.py'
spec=importlib.util.spec_from_file_location('shadow_split_probe',path)
module=importlib.util.module_from_spec(spec); sys.modules[spec.name]=module; spec.loader.exec_module(module)

def main():
    static=[((0.,0.),(1.,1.))]
    probes=[((-1.,.5),(2.,.5)),((-1.,2.),(2.,2.)),((-1.,0.),(2.,0.)),((0.,0.),(0.,0.))]
    for seed in (19,29,39):
        rng=random.Random(seed); split=module.SplitVisibility(static)
        segments=probes+[((rng.uniform(-3,3),rng.uniform(-3,3)),(rng.uniform(-3,3),rng.uniform(-3,3))) for _ in range(100)]
        for frame in range(3):
            dynamic=[((frame*.25,1.5),(frame*.25+1,2.5))]
            for segment in segments:
                expected=not module.blocked(segment,static+dynamic)
                assert split.visible(segment,dynamic)==expected
        assert split.counters.static_queries==len(segments)
        assert split.counters.cache_hits==2*len(segments)
        assert split.counters.dynamic_queries < 3*len(segments)
        split.replace_static([])
        assert split.visible(probes[0],[]) and split.counters.static_queries==len(segments)+1
        # A moving light changes the endpoint and must not hit the cache.
        split.visible((probes[0][0],(2.,.5001)),[])
        assert split.counters.static_queries==len(segments)+2
    try: split.visible(((0.,float('nan')),(1.,2.)),[])
    except ValueError: pass
    else: raise AssertionError('non-finite endpoint accepted')

if __name__=='__main__': main()
