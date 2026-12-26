"""Exercise PNG texture conversion through the actual CPU or DXR renderer."""
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image
    import numpy  # noqa: F401
except ImportError:
    raise SystemExit(77)

ROOT=Path(__file__).resolve().parents[1]


def linear(c):
    x=c/255
    return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4


def main():
    exe=Path(sys.argv[1]).resolve()
    dxr="--dxr" in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        image=d/"texture.png"
        Image.new("RGBA",(1,1),(128,32,224,128)).save(image)
        tool=ROOT/"tools/image_to_pfm.py"
        subprocess.run([sys.executable,tool,image,d/"color.pfm","--alpha","ignore"],check=True)
        subprocess.run([sys.executable,tool,image,d/"alpha.pfm","--channel","alpha"],check=True)
        (d/"manual-color.pfm").write_bytes(b"PF\n1 1\n-1.0\n"+struct.pack("<3f",*(linear(c) for c in (128,32,224))))
        (d/"manual-alpha.pfm").write_bytes(b"Pf\n1 1\n-1.0\n"+struct.pack("<f",128/255))
        template="""size 24 24
camera 0 1 4 0 1 0 0 1 0 36
material base diffuse .7 .7 .7
material lamp light 12 12 12
quad base -1 0 0 2 0 0 0 2 0
quad lamp -.4 2 -.4 .8 0 0 0 0 .8
{maps}
"""
        modes=("color","alpha","combined")
        for mode in modes:
            scenes=[]
            for prefix in ("","manual-"):
                scene=d/(prefix+mode+".rt")
                maps=[]
                if mode in ("color","combined"):
                    maps.append("albedo-map base "+prefix+"color.pfm")
                if mode in ("alpha","combined"):
                    maps.append("opacity-map "+prefix+"alpha.pfm")
                scene.write_text(template.format(maps="\n".join(maps)))
                scenes.append(scene)
            images=[]
            for i,scene in enumerate(scenes):
                out=d/(mode+str(i)+".pfm")
                flags=["--no-stats","--compact-mesh"] if dxr else ["--single8"]
                result=subprocess.run([exe,scene,out,"4","9023","4","--camera-strata",*flags],capture_output=True,text=True)
                assert result.returncode==0,result.stderr
                images.append(out.read_bytes())
            assert images[0]==images[1],mode
            if mode == "combined":
                # The map must affect visibility, not merely bind successfully.
                (d/"transparent.pfm").write_bytes(b"Pf\n1 1\n-1.0\n"+struct.pack("<f",0.0))
                transparent=d/"transparent.rt"
                transparent.write_text(template.format(maps="albedo-map base color.pfm\nopacity-map transparent.pfm"))
                out=d/"transparent-render.pfm"
                flags=["--no-stats","--compact-mesh"] if dxr else ["--single8"]
                result=subprocess.run([exe,transparent,out,"4","9023","4","--camera-strata",*flags],capture_output=True,text=True)
                assert result.returncode==0,result.stderr
                assert out.read_bytes()!=images[0], "opacity map did not change visibility"


if __name__=="__main__":
    main()
