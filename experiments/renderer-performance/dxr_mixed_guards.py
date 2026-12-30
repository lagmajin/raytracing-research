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

# Compare GPU classification and cache invalidation across fresh processes.
from tempfile import TemporaryDirectory
with TemporaryDirectory(dir=root) as cache:
    def run(mode, gpu=False, hit=False, expected=1):
        dst=root/"probe.pfm"
        opts=["--gpu-quant"] if gpu else ["--vertex-cache",cache]
        subprocess.run(["out/build722/Release/rt_dxr_agility.exe",scene,dst,"1","42","2",mode,*opts],
                       check=True,stdout=subprocess.DEVNULL)
        info=json.loads(Path(str(dst)+".json").read_text())
        assert info["mixed_clusters"]==expected
        assert bool(info["vertex_cache_hit"])==hit
        assert bool(info["vertex_cache_written"])==(not gpu and not hit)
        return dst.read_bytes()

    fine="--mixed-clas-fine"
    src=scene.read_text()
    reference=(root/(fine+".pfm")).read_bytes()
    assert run(fine,gpu=True)==reference
    assert run(fine)==reference
    assert run(fine,hit=True)==reference
    entry,=Path(cache).glob("*.bin")
    data=entry.read_bytes()
    entry.write_bytes(data[:-1]+bytes([data[-1]^1]))
    assert run(fine)==reference
    entry.write_bytes(data[:25])
    assert run(fine)==reference
    run("--mixed-clas")
    scene.write_text(src.replace("camera 0 0 1","camera 0 0 1.1"))
    run(fine,hit=True)
    scene.write_text(src.replace("0.01 0 0","0.011 0 0"))
    run(fine)
    # Change emission only, keeping every position fixed.
    scene.write_text(src.replace("material plain diffuse","material plain light"))
    run(fine,expected=0)
    scene.write_text(src)
