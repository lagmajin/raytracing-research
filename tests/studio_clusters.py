"""Vulkan Studio regression. Visible triangle #65 has local index zero in cluster 1."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
from studio_service import Studio

for key in list(os.environ):
    if key.startswith("RT_STUDIO_"):
        del os.environ[key]

with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    scene=folder/"native.rt"
    image=folder/"result.pfm"
    scene.with_suffix(".wfl").write_text("""2 0 3
0 1 2 1 0 0 0 0 0 0 0 0 1 1 1 0
1 2 1 1 0 0 0 0 0 0 0 0 .3 .2 .1 0
""")
    (folder/"fiber.obj").write_text("v 0 -2 0\nv 0 -2 .25\nv 0 2 0\nf 1 2 3\n")
    header="""size 128 96
camera 2 0 2 0 0 0 0 1 0 45
material remote diffuse .1 .9 .1
material panel diffuse .9 .1 .1
material strand1 hair .3 .1 .05 transmit .4 .4 .4
env .8 .8 .8
"""
    images=[]
    for offscreen in (0,64):
        scene.write_text(header+"".join(
            f"triangle remote {20+j} 0 -1 1 0 0 0 1 0\n" for j in range(offscreen))+
            "triangle panel -8 -8 -1 20 0 0 0 20 0\nobj strand1 fiber.obj\n")
        for clusters in (False,True):
            if clusters:
                os.environ["RT_STUDIO_CLAS"]="1"
            else:
                os.environ.pop("RT_STUDIO_CLAS",None)
            with Studio("vulkan",scene,image,12) as studio:
                if clusters and not studio.ready["clas"]:
                    print("SKIP: cluster acceleration structures unavailable")
                    sys.exit(77)
                assert studio.ready["clusters"]==(1+offscreen//64 if clusters else 0)
                studio.render()
                images.append(image.read_bytes())
        assert images[-2]==images[-1]
    print("Single and partial second cluster match ordinary BLAS")
