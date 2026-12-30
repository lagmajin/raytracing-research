"""DXR 2.0 guard regression. All three groups fit both quantization grids."""
from pathlib import Path
import json
import subprocess

root = Path("out/dxr-mixed/guards")
root.mkdir(parents=True, exist_ok=True)
scene = root/"guards.rt"
with scene.open("w") as f:
    f.write("size 64 64\ncamera 0 0 1 0 0 0 0 1 0 30\n")
    f.write("material light0 light 2 2 2\nmaterial plain diffuse .5 .5 .5\n")
    for i in range(126):
        # Group 0 contains a light, group 1 has one thin non-emissive face.
        mat = "light0" if i == 0 else "plain"
        width = .00001 if i == 42 else .01
        x = (i//42-1)*.13+(i%7-3)*.015
        y = ((i%42)//7-3)*.015
        f.write(f"quad {mat} {x} {y} 0 {width} 0 0 0 .01 0\n")
for mode in ("--mixed-clas", "--mixed-clas-fine"):
    output = root/(mode+".pfm")
    subprocess.run(["out/build722/Release/rt_dxr_agility.exe", scene, output, "1", "42", "2", mode], check=True)
    info = json.loads(Path(str(output)+".json").read_text())
    assert info["cluster_count"] == 3 and info["mixed_clusters"] == 1
    assert info["packed_bytes"] == 2*42*72 + 42*36 + 12
