"""Standalone bpy regression for OBJ corner normals, splits and scale."""
from pathlib import Path
import subprocess
import sys
import tempfile

import bpy
import numpy as np


def check():
    mesh = bpy.data.meshes.new('crease')
    mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0),(0,0,1)], [], [(0,1,2),(0,3,1)])
    mesh.update()
    for face in mesh.polygons:
        face.use_smooth = True
    mesh.normals_split_custom_set([(0,0,1)]*3 + [(0,1,1)]*3)
    obj = bpy.data.objects.new('scaled',mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.scale = (1,2,1)
    bpy.data.objects['Cube'].hide_render = True
    script = Path(__file__).resolve().parents[1]/'experiments/renderer-performance/blender_geometry.py'
    with tempfile.TemporaryDirectory() as tmp:
        blend = Path(tmp)/'normals.blend'
        bpy.ops.wm.save_as_mainfile(filepath=str(blend))
        subprocess.run([sys.executable,str(script),str(blend),str(blend.with_suffix('.rt')),'--studio'],check=True)
        normals,faces = [],[]
        for line in blend.with_suffix('.obj').read_text().splitlines():
            words = line.split()
            if words[0]=='vn':
                normals.append(list(map(float,words[1:])))
            if words[0]=='f':
                faces.append([normals[int(w.split('/')[2])-1] for w in words[1:]])
        assert len(faces)==2
        np.testing.assert_allclose(faces[0],[[0,0,1]]*3,atol=.001)
        np.testing.assert_allclose(faces[1],np.array([[0,1,2]]*3)/np.sqrt(5),atol=.001)


if __name__=='__main__':
    check()
