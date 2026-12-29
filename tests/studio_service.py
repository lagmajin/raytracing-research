"""Resident Studio vs independent GPU renders, including edit rollback."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
from studio_service import Studio
from studio_auto import studio_command
from studio_tubes import convert

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    src=root/"strand.rt"
    src.write_text("""size 128 96
camera 2 0 2 0 0 0 0 1 0 45
material panel diffuse .5 .5 .5
material strand1 hair .3 .1 .05 transmit .4 .4 .4
env .8 .8 .8
triangle panel -8 -8 -1 20 0 0 0 20 0
obj strand1 sample.obj
""")
    src.with_suffix(".wfl").write_text("""2 0 3
0 1 2 1 0 0 0 0 0 0 0 0 1 1 1 0
1 2 1 1 0 0 0 0 0 0 0 0 .3 .2 .1 0
""")
    (root/"sample.obj").write_text("""v -.25 -2 0
v .25 -2 0
v -.25 2 0
v .25 2 0
f 1 2 3
f 3 2 4
""")
    scene=root/"native.rt"
    convert(src,scene,native=True)
    if "--filter-audit" in sys.argv:
        for key in list(os.environ):
            if key.startswith("RT_STUDIO_"):
                del os.environ[key]
        target=root/"filtered.pfm"
        for api in ("dxr","vulkan"):
            images=set()
            for mode in ("raw","default","split","neural","combined"):
                with Studio(api,scene,target,denoise=mode) as worker:
                    worker.render()
                    original=target.read_bytes()
                    images.add(original)
                    worker.render(light=0,gain=0)
                    assert original!=target.read_bytes(),(api,mode,"edit")
                    worker.render()
                    assert original==target.read_bytes(),(api,mode,"reset")
            assert len(images)==5,(api,len(images))
            print(api,"filter replay OK")
        sys.exit(0)
    # Optional queue audit with a nonempty final tile smaller than a wave.
    if "--queue-tail" in sys.argv:
        scene.write_text(scene.read_text().replace("size 128 96","size 127 97"))
        for key in list(os.environ):
            if key.startswith("RT_STUDIO_"):
                del os.environ[key]
        for api in ("dxr","vulkan"):
            reference=None
            target=root/"tail.pfm"
            for mode in ("64","32","128","bfs","top2","top3","compact","secondary","range","tile32","tile64","late"):
                os.environ["RT_STUDIO_LOCAL"]=mode
                with Studio(api,scene,target) as renderer:
                    renderer.render()
                image=target.read_bytes()
                if reference is None:
                    reference=image
                    assert b"127 97" in image[:64] and len(image)>127*97*12
                assert image==reference,(api,mode)
                print(api,mode,"partial tile OK",flush=True)
        sys.exit(0)
    changed=root/"changed.rt"
    changed.write_text(scene.read_text().replace("diffuse .5 .5 .5","diffuse 1 0 0"))
    changed.with_suffix(".wfl").write_text(scene.with_suffix(".wfl").read_text().replace("1 1 1 0\n","0 0 0 0\n"))
    out=root/"beauty.pfm"
    for k in list(os.environ):
        if k.startswith("RT_STUDIO_"):
            del os.environ[k]
    os.environ.update(RT_STUDIO_NATIVE="1",RT_STUDIO_INDIRECT="1",RT_STUDIO_LUT="1")
    for api in ("dxr","vulkan"):
        def fresh(path):
            subprocess.run(studio_command(api,path,out,"wave",12),check=True)
            return out.read_bytes()
        baseline=fresh(scene)
        reference=fresh(changed)
        assert reference!=baseline
        with Studio(api,scene,out) as studio:
            assert studio.render()["update_bytes"]==0 and out.read_bytes()==baseline
            edit=dict(light=0,gain=0,material=0,rgb=(1,0,0))
            assert studio.render(**edit)["update_bytes"]==252
            assert out.read_bytes()==reference
            for invalid in [dict(light=2),dict(material=1),dict(pitch=2)]:
                try:
                    studio.render(**invalid)
                except ValueError:
                    continue
                raise AssertionError(invalid)
            assert studio.render(**edit)["update_bytes"]==0 and out.read_bytes()==reference
            assert studio.render(light=0,gain=0)["update_bytes"]==12
            assert out.read_bytes() not in (baseline,reference)
            last=out.read_bytes()
            assert studio.trace()["update_bytes"]==240 and out.read_bytes()==last
            assert studio.render(yaw=.15)["update_bytes"]==0 and out.read_bytes()!=baseline
            assert studio.render()["update_bytes"]==0 and out.read_bytes()==baseline
            print(api,"resident scene and edits OK")

        # Replay and continuation statistics must reset on every independent view.
        for area, ears in (("1","1"), ("guard","compact")):
            os.environ.update(RT_STUDIO_AREA=area, RT_STUDIO_EARS=ears)
            expected=fresh(scene)
            with Studio(api,scene,out) as studio:
                studio.render(yaw=.15)
                studio.trace()
                studio.render()
                assert out.read_bytes()==expected
            del os.environ["RT_STUDIO_AREA"],os.environ["RT_STUDIO_EARS"]
        print(api,"area and continuation histories OK")

        for mode in ("1","gradient","stats","gradient-stats"):
            os.environ["RT_STUDIO_SURFACE"]=mode
            with Studio(api,scene,out) as studio:
                studio.render()
                original=out.read_bytes()
                studio.render(yaw=.15)
                studio.render()
                assert out.read_bytes()==original
            del os.environ["RT_STUDIO_SURFACE"]
        print(api,"world surface cache reset OK")

        for name, mode in (("WINDOW","1"), ("WINDOW","stats"), ("PAIR","fixed"),
                           ("PAIR","mutual"), ("PAIR","mutual-stats")):
            os.environ["RT_STUDIO_"+name]=mode
            with Studio(api,scene,out) as studio:
                studio.render()
                original=out.read_bytes()
                studio.render(yaw=.15)
                studio.render()
                assert out.read_bytes()==original
            del os.environ["RT_STUDIO_"+name]
        print(api,"continuation and spatial reset OK")

        # A glass sheet between both point lights and the panel. The same
        # shader variant must preserve opaque blockers.
        covered=root/"covered.rt"
        covered.with_suffix(".wfl").write_bytes(scene.with_suffix(".wfl").read_bytes())
        for finish in ("glass 1 1 1 1.45","diffuse .5 .5 .5"):
            covered.write_text(scene.read_text().replace("obj strand1",f"""material sheet {finish}
triangle sheet -6 .8 -6 20 0 0 0 0 20
obj strand1"""))
            regular=fresh(covered)
            os.environ["RT_STUDIO_GLASS"]="1"
            clear=fresh(covered)
            del os.environ["RT_STUDIO_GLASS"]
            assert (regular!=clear)==finish.startswith("glass")
        print(api,"glass and opaque shadows OK")

        # RGB endpoints are exact codes. Use a non-multiple of eight texels
        # to exercise the final partially packed Vulkan vector.
        import struct
        atlas=root/"endpoints.pfm"
        atlas.write_bytes(b"PF\n3 3\n-1.0\n"+struct.pack("<fff",1,0,1)*9)
        covered.write_text(scene.read_text().replace("material panel diffuse .5 .5 .5",
            "material panel diffuse .5 .5 .5\nalbedo-map panel endpoints.pfm"))
        regular=fresh(covered)
        assert regular!=baseline
        for mode in ("1","quality"):
            os.environ["RT_STUDIO_NTC"]=mode
            packed=fresh(covered)
            del os.environ["RT_STUDIO_NTC"]
            assert regular==packed
        print(api,"packed endpoints OK")

        # A sloping tangent normal must redirect camera rays. Keep roughness
        # fixed and use the same GGX branch and sampler for the two images.
        atlas.write_bytes(b"PF\n3 3\n-1.0\n"+struct.pack("<fff",.15,.65,.45)*9)
        (root/"pane.obj").write_text("""v -6 -6 .4
v 14 -6 .4
v -6 14 .4
vt 0 0
vt 1 0
vt 0 1
f 1/1 2/2 3/3
""")
        covered.write_text(scene.read_text().replace("obj strand1","""material pane glass 1 1 1 1.45
albedo-map pane endpoints.pfm
obj pane pane.obj
obj strand1"""))
        os.environ["RT_STUDIO_GLASS"]="1"
        plain=fresh(covered)
        os.environ["RT_STUDIO_NORMAL"]="1"
        mapped=fresh(covered)
        assert mapped!=plain
        os.environ["RT_STUDIO_NTC"]="vector"
        vector=fresh(covered)
        assert vector!=plain
        assert vector==fresh(covered)
        os.environ["RT_STUDIO_NTC"]="quality"
        os.environ["RT_STUDIO_NAS"]="1"
        fresh(covered)
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
        from pfm import read_pfm
        pixels=read_pfm(out)
        assert pixels.min()>=0 and pixels.max()>0
        for key in ("GLASS","NORMAL","NTC","NAS"):
            del os.environ["RT_STUDIO_"+key]
        print(api,"rough transmission and normals OK")
