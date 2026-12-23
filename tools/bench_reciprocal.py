"""Conservative reciprocal traversal with and without leaf optimizations."""
from bench_faces import mesh
from bench_sphere4 import scenes,run,Path

if __name__=="__main__":
    base=["--sah","--avx2","--compact8","--near-auto"]
    leaf=base+["--cache-faces","--sphere4","full","3"]
    run(Path("out/reciprocal"),dict(**scenes(),mesh=mesh()),
        {"base":base,"inv":base+["--reciprocal"],"leaf":leaf,
         "both":leaf+["--reciprocal"]},("reciprocal","avx2","sphere_packets"))
