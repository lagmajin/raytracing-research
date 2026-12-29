"""Real studio rendering with isolated cache, corruption and geometry edits."""
from contextlib import redirect_stdout
from pathlib import Path
import io
import os
import sys
import tempfile
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
from studio_auto import draw


def test(api,root):
    scene=root/"test.rt"
    scene.write_text("""size 64 48
camera 0 0 3 0 0 0 0 1 0 45
material a hair .7 .2 .1 transmit .4 .3 .2
env .05 .05 .05
obj a test.obj
""")
    scene.with_suffix(".wfl").write_text("1 0 3\n0 1 2 1 0 0 0 0 0 0 0 0 5 5 5 0\n")
    source=scene.with_suffix(".obj")
    with source.open("w",newline="\n") as file:
        for i in range(13000):
            x=0 if not i else 10+i
            file.write(f"usemtl a\nv {x} 1 0\nvt 0 0\nv {x-1} -1 0\nvt 1 0\nv {x+1} -1 0\nvt 0 1\nf")
            for j in range(i*3+1,i*3+4):
                file.write(f" {j}/{j}")
            file.write("\n")
    cache=root/api
    os.environ["RT_STUDIO_CACHE"]=str(cache)

    def render(expected):
        log=io.StringIO()
        with redirect_stdout(log):
            _,image=draw(api,scene,root/"test.pfm","wave",2)
        for kind in ("mesh","blas"):
            assert f"studio_{kind}_cache={expected}" in log.getvalue(),log.getvalue()
        return image

    first=render("miss")
    assert np.array_equal(first,render("hit"))
    for path in cache.glob("*.bin"):
        with path.open("r+b") as file:
            file.truncate(17)
    assert np.array_equal(first,render("miss"))
    assert np.array_equal(first,render("hit"))
    with source.open("r+b") as file:
        file.seek(len(b"usemtl a\nv "))
        file.write(b"2")
    assert not np.array_equal(first,render("miss"))
    print(api,"mesh/BLAS restore, corruption fallback and same-size edit OK")
    texture=root/"sample.pfm"
    texture.write_bytes(b"PF\n1 1\n-1.0\n"+np.array([.5,.25,.75],dtype="<f4").tobytes())
    scene.write_text(scene.read_text()+"material painted diffuse 1 1 1\nalbedo-map painted sample.pfm\n")
    os.environ["RT_STUDIO_SNAPSHOT"]=str(cache)
    try:
        def snapshot(expected):
            log=io.StringIO()
            with redirect_stdout(log):
                _,image=draw(api,scene,root/"snap.pfm","wave",2)
            assert "studio_scene_cache="+expected in log.getvalue(),log.getvalue()
            return image
        ref=snapshot("miss")
        assert np.array_equal(ref,snapshot("hit"))
        texture.write_bytes(texture.read_bytes()[:-4]+np.array([.25],dtype="<f4").tobytes())
        snapshot("miss")
        for p in cache.glob("studio-scene-*.bin"):
            with p.open("r+b") as f: f.truncate(20)
        snapshot("miss")
        print(api,"scene restore, texture edit and truncation OK")
    finally:
        del os.environ["RT_STUDIO_SNAPSHOT"]


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for backend in ("dxr","vulkan"):
            test(backend,Path(tmp))
