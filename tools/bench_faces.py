"""Cross a static face cache with four-wide sphere roots."""
from bench_sphere4 import scenes,run,Path

def mesh():
    room=scenes()["room"]
    lines=[l for l in room.splitlines() if not l.startswith("quad white -1 0 1")]
    for i in range(16):
        for j in range(16):
            x,z=i/8-1,j/8-1
            lines.extend([f"triangle white {x} 0 {z+.125} .125 0 0 0 0 -.125",
                          f"triangle white {x+.125} 0 {z} -.125 0 0 0 0 .125"])
    return "\n".join(lines)+"\n"

if __name__=="__main__":
    base=["--sah","--avx2","--compact8","--near-auto"]
    sphere=base+["--sphere4","full","3"]
    run(Path("out/faces"),dict(**scenes(),mesh=mesh()),
        {"base":base,"cache":base+["--cache-faces"],"sphere":sphere,
         "both":sphere+["--cache-faces"]},("face_bytes","sphere_bytes","sphere_packets"))
