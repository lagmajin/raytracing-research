"""Include ray packing, result conversion and memory stores in all batch timings."""
from bench_ray_stream import root, inputs, measure, seeds

if __name__=="__main__":
    folder=root/"packets"
    folder.mkdir(exist_ok=True)
    for name,text in inputs().items():
        measure(name,text,folder,rounds=12,trial_seeds=seeds,extra=("packets",))
