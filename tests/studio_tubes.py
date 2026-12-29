"""Check the tube proxy layout and analytic GPU silhouette on an oblique ray."""
import os
from pathlib import Path
import sys
import tempfile
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
from studio_tubes import convert
from studio_auto import draw

with tempfile.TemporaryDirectory() as folder:
    root=Path(folder)
    src=root/"strand.rt"
    src.write_text("""size 128 96
camera 2 0 2 0 0 0 0 1 0 45
material strand1 hair .3 .1 .05 transmit .4 .25 .15
env .8 .8 .8
material other diffuse .5 .5 .5
triangle other 50 0 0 1 0 0 0 1 0
obj strand1 sample.obj
""")
    src.with_suffix(".wfl").write_text("1 0 3\n0 1 2 1 0 0 0 0 0 0 0 0 .1 .1 .1 0\n")
    (root/"sample.obj").write_text("""v -.25 -2 0
v .25 -2 0
v -.25 2 0
v .25 2 0
f 1 2 3
f 3 2 4
""")
    tube=root/"tube.rt"
    convert(src,tube)
    native=root/"native.rt"
    convert(src,native,native=True)
    mesh=(root/"tube-strand1.obj").read_text().splitlines()
    assert len(mesh)==24
    points=[]
    for row in mesh:
        op,*nums=row.split()
        if op=="v":
            points.append(np.array(nums,float))
        else:
            a,b,c=[points[int(i)-1] for i in nums]
            normal=np.cross(b-a,c-a)
            center=a+.5*(b+c-2*a)-.25*normal/np.linalg.norm(normal)
            assert np.linalg.norm(center)<1e-6
    for api in ("dxr","vulkan"):
        os.environ.pop("RT_STUDIO_TUBES",None)
        _,box=draw(api,tube,root/"box.pfm","wave",4)
        os.environ["RT_STUDIO_TUBES"]="1"
        _,round_image=draw(api,tube,root/"round.pfm","wave",4)
        # Square support along the diagonal is sqrt(2) times the cylinder.
        def width(image):
            y=image[48].mean(axis=1)
            return np.count_nonzero(abs(y-y[0])>.05)
        print(api,width(box),width(round_image))
        assert 0 < width(round_image) < width(box)
        os.environ.pop("RT_STUDIO_TUBES")
        os.environ["RT_STUDIO_NATIVE"]="1"
        _,analytic=draw(api,native,root/"native.pfm","wave",4)
        # Colored transmission must keep the analytic path when the LUT
        # is requested. The batch yield must not change any samples.
        os.environ.update(RT_STUDIO_LUT="1",RT_STUDIO_PACE="1",RT_STUDIO_TIGHT="1")
        _,fallback=draw(api,native,root/"fallback.pfm","wave",4)
        assert np.array_equal(fallback,analytic)
        gray=root/"gray.rt"
        gray.write_text(native.read_text().replace("transmit .4 .25 .15","transmit .8 .8 .8"))
        gray.with_suffix(".wfl").write_bytes(native.with_suffix(".wfl").read_bytes())
        _,lut=draw(api,gray,root/"lut.pfm","wave",4)
        for key in ("RT_STUDIO_LUT","RT_STUDIO_PACE","RT_STUDIO_TIGHT"):
            del os.environ[key]
        _,exact=draw(api,gray,root/"exact.pfm","wave",4)
        assert np.max(np.abs(lut-exact)) < .001
        for key in ("FIBER","LINKS","BOUNCE"):
            os.environ["RT_STUDIO_"+key]="1"
        _,special=draw(api,gray,root/"special.pfm","wave",4)
        np.testing.assert_array_equal(special,exact)
        for key in ("FIBER","LINKS","BOUNCE"):
            del os.environ["RT_STUDIO_"+key]
        # Partial 64-lane queue and incomplete 128-lane shadow group.
        edge=root/"edge.rt"
        edge.write_text(gray.read_text().replace("128 96","127 95",1))
        edge.with_suffix(".wfl").write_bytes(gray.with_suffix(".wfl").read_bytes())
        _,edge_ref=draw(api,edge,root/"edge_ref.pfm","wave",4)
        assert edge_ref.shape[:2]==(95,127)
        for variant in ("32","128","root","direction","light","endpoint","branch","lean","inline","tail","mask3:lean","mask3:32","mask3:128"):
            os.environ["RT_STUDIO_LOCAL"]=variant
            _,routed=draw(api,edge,root/"routed.pfm","wave",4)
            np.testing.assert_array_equal(routed,edge_ref)
        del os.environ["RT_STUDIO_LOCAL"]
        _,ref12=draw(api,edge,root/"ref12.pfm","wave",12)
        os.environ.update(RT_STUDIO_LOCAL="mask10",RT_STUDIO_FLOW="busy")
        _,async12=draw(api,edge,root/"async12.pfm","wave",12)
        np.testing.assert_array_equal(async12,ref12)
        os.environ["RT_STUDIO_FLOW"]="auto"
        os.environ["RT_STUDIO_LOCAL"]="mask3:32" if api=="dxr" else "mask7:32"
        _,tuned=draw(api,edge,root/"tuned12.pfm","wave",12)
        np.testing.assert_array_equal(tuned,ref12)
        os.environ.update(RT_STUDIO_LOCAL="mask10",RT_STUDIO_FLOW="busy")
        if api=="dxr":
            os.environ["RT_STUDIO_LOOKAHEAD"]="1"
            _,ahead12=draw(api,edge,root/"ahead12.pfm","wave",12)
            np.testing.assert_array_equal(ahead12,ref12)
            del os.environ["RT_STUDIO_LOOKAHEAD"]
        del os.environ["RT_STUDIO_LOCAL"],os.environ["RT_STUDIO_FLOW"]
        # Mixed hair/background lanes must keep every pixel.
        switches=("WAVE","SYNC","PARTITION") if api=="vulkan" else ("WAVE","SYNC","GRAPH")
        for key in switches:
            os.environ["RT_STUDIO_"+key]="1"
        _,grouped=draw(api,gray,root/"grouped.pfm","wave",4)
        np.testing.assert_array_equal(grouped,exact)
        for key in switches:
            del os.environ["RT_STUDIO_"+key]
        os.environ.update(RT_STUDIO_RAYS="1", RT_STUDIO_TIMING="1", RT_STUDIO_STAGES="1")
        _,counts=draw(api,gray,root/"counts.pfm","wave",4)
        assert np.all(counts[...,0]==4) and np.all(counts>=0) and np.all(counts==np.floor(counts))
        for key in ("RT_STUDIO_RAYS","RT_STUDIO_TIMING","RT_STUDIO_STAGES"):
            del os.environ[key]
        for experiment in ("DEEP","GUIDE","PT","NRC","ROULETTE","LIGHT_MAP","WORLD","SPATIAL","AUTO","LENS","FOCUS","INDIRECT","STRATA","AREA","EARS","BVNDF"):
            os.environ["RT_STUDIO_"+experiment]="1"
            _,trial=draw(api,gray,root/(experiment+".pfm"),"wave",8)
            assert np.isfinite(trial).all()
            del os.environ["RT_STUDIO_"+experiment]
        for option in ("INDIRECT","AREA","EARS"):
            os.environ["RT_STUDIO_"+option]="1"
        _,combined=draw(api,gray,root/"area-ears.pfm","wave",12)
        assert np.isfinite(combined).all() and combined.max()>0
        for option in ("INDIRECT","AREA","EARS"):
            del os.environ["RT_STUDIO_"+option]
        # The same static sample sequence divided into four resolves.
        os.environ["RT_STUDIO_FRAMES"]="4"
        _,sequenceImage=draw(api,gray,root/"sequence.pfm","wave",4)
        os.environ["RT_STUDIO_FINAL_ONLY"]="1"
        if os.name=="nt":
            os.environ["RT_STUDIO_SLICE"]="2"
        _,sliced=draw(api,gray,root/"sliced.pfm","wave",4)
        np.testing.assert_array_equal(sequenceImage,sliced)
        os.environ.pop("RT_STUDIO_SLICE",None)
        del os.environ["RT_STUDIO_FINAL_ONLY"]
        del os.environ["RT_STUDIO_FRAMES"]
        _,singleImage=draw(api,gray,root/"single.pfm","wave",16)
        np.testing.assert_allclose(sequenceImage,singleImage,rtol=1e-5,atol=1e-6)
        sequence = ("FRAMES","WORLD","LIGHT_MAP","SPATIAL","STOP","WIDE","INDEPENDENT","FOCUS")
        for key in sequence:
            os.environ["RT_STUDIO_"+key]="3" if key=="FRAMES" else "1"
        _,history=draw(api,gray,root/"history.pfm","wave",12)
        assert np.isfinite(history).all() and history.max()>0
        for key in sequence:
            del os.environ["RT_STUDIO_"+key]
        os.environ.pop("RT_STUDIO_NATIVE")
        print(api,"native",width(analytic))
        assert abs(width(analytic)-width(round_image))<=1
