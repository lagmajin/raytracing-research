"""Run with Blender 4.3 bpy. Exercise named eyebrow and fuzz Curves."""
from pathlib import Path
import sys
import tempfile
from io import StringIO
import bpy
from mathutils import Vector

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/renderer-performance"))
from studio_hair import export_hair

with tempfile.TemporaryDirectory() as tmp:
    for name,radius in (("Eyebrow",.002),("PeachFuzz",.0001)):
        data=bpy.data.hair_curves.new(name)
        data.add_curves([3])
        data.attributes.new("radius","FLOAT","POINT")
        for i,pt in enumerate(data.curves[0].points):
            pt.position=(i*.01,0,0)
            pt.radius=radius*(1-.4*i)
        obj=bpy.data.objects.new(name,data)
        bpy.context.scene.collection.objects.link(obj)
    scene=StringIO()
    export_hair(bpy.context.evaluated_depsgraph_get(),Vector((0,0,1)),Path(tmp)/"test.rt",scene)
    assert scene.getvalue().count("obj strand")==2
    widths=[]
    for p in Path(tmp).glob("*.obj"):
        lines=p.read_text().splitlines()
        v=[Vector(tuple(map(float,s.split()[1:]))) for s in lines if s.startswith("v ")]
        assert len(v)==6 and (v[0]-v[1]).length>(v[4]-v[5]).length>0
        widths.append((v[0]-v[1]).length)
    assert max(widths)>19*min(widths)
    print("eyebrow and fuzz curves OK")
