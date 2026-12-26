"""Nested .rt includes preserve renderer behavior and relative asset resolution."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    exe=Path(sys.argv[1]).resolve()
    dxr="--dxr" in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        sub=d/"sub"
        sub.mkdir()
        (sub/"tex.pfm").write_bytes(b"PF\n1 1\n-1.0\n"+struct.pack("<3f",.3,.8,.5))
        (sub/"mesh.obj").write_text("v -.7 0 0\nv .7 0 0\nv 0 1.3 0\nvt 0 0\nvt 1 0\nvt .5 1\nf 1/1 2/2 3/3\n")
        (sub/"materials.rt").write_text("material red diffuse .7 .5 .4\nalbedo-map red tex.pfm\n")
        (sub/"geometry.rt").write_text("obj red mesh.obj\n")
        (sub/"group.rt").write_text("include materials.rt\ninclude geometry.rt\n")
        head="size 24 24\ncamera 0 .8 4 0 .8 0 0 1 0 36\n"
        tail="material lamp light 12 12 12\nquad lamp -.4 2 -.4 .8 0 0 0 0 .8\n"
        nested=d/"nested.rt"
        nested.write_text(head+"include sub/group.rt\n"+tail)
        flat=d/"flat.rt"
        flat.write_text(head+"material red diffuse .7 .5 .4\nalbedo-map red sub/tex.pfm\nobj red sub/mesh.obj\n"+tail)
        def render(scene,dest):
            flags=["--no-stats","--compact-mesh"] if dxr else ["--single8","--workers","2"]
            return subprocess.run([exe,scene,dest,"4","8017","4","--camera-strata",*flags],
                                  capture_output=True,text=True)
        a,b=d/"nested.pfm",d/"flat.pfm"
        for scene,out in ((nested,a),(flat,b)):
            result=render(scene,out)
            assert result.returncode==0,result.stderr
        assert a.read_bytes()==b.read_bytes()
        (sub/"geometry.rt").write_text("include group.rt\n")
        result=render(nested,a)
        assert result.returncode!=0 and "cycle" in result.stderr and "geometry.rt:1" in result.stderr
        (sub/"geometry.rt").write_text("include missing.rt\n")
        result=render(nested,a)
        assert result.returncode!=0 and "geometry.rt:1" in result.stderr
        (sub/"geometry.rt").write_text("include x.rt extra\n")
        result=render(nested,a)
        assert result.returncode!=0 and "geometry.rt:1" in result.stderr
        # Root plus 63 nested files is allowed, the next file is rejected.
        for i in range(63):
            (d/f"d{i}.rt").write_text(f"include d{i+1}.rt\n" if i<62 else "sphere red 0 .5 0 .4\n")
        nested.write_text(head+"material red diffuse .7 .5 .4\ninclude d0.rt\n"+tail)
        result=render(nested,a)
        assert result.returncode==0,result.stderr
        (d/"d62.rt").write_text("include d63.rt\n")
        (d/"d63.rt").write_text("sphere red 0 .5 0 .4\n")
        result=render(nested,a)
        assert result.returncode!=0 and "depth" in result.stderr


if __name__=="__main__":
    main()
