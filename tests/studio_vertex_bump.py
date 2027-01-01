"""Run with standalone bpy. Test corner paint and physical UV slope on one triangle."""
from pathlib import Path
from types import SimpleNamespace as Record
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'experiments/renderer-performance'))
from blender_studio import bake_detail, sky_split


def check():
    probe = np.ones((32,64,3))
    for axis in range(3):
        np.testing.assert_allclose(sky_split(probe,axis,1), .5)
    probe[:,32:] *= 3
    np.testing.assert_allclose(sky_split(probe,0,1), .75)
    np.testing.assert_allclose(sky_split(probe*0,0,1), .5)
    vertices = [Vector(p) for p in ((0,0,0),(2,0,0),(0,1,0))]
    uv = [Record(uv=v) for v in ((0,0),(1,0),(0,1))]
    tri = Record(loops=(0,1,2), vertices=(0,1,2), material_index=0)
    paint = Record(domain='CORNER', data=[Record(color=c) for c in np.eye(3)])
    mesh = Record(uv_layers=Record(active=Record(data=uv)), loop_triangles=[tri],
                  color_attributes={'paint':paint})
    base = np.full((8,8,3), .5, dtype=np.float32)
    raw = np.broadcast_to((np.arange(8)[None,:,None]+.5)/8, base.shape)
    def bake(overlay, bump):
        return bake_detail(base,raw,mesh,0,vertices,Matrix.Identity(4),overlay,bump)
    image = bake(('paint',1),None)
    np.testing.assert_allclose(image[1,2], [.5,2.5/8,1.5/8])
    np.testing.assert_array_equal(image[7,7], base[7,7])
    assert bake(('missing',1),None) is base
    for sign in (1,-1):
        atlas = bake(None,(1,sign))
        np.testing.assert_allclose(atlas[1,10,1:]*2-1, [-sign/np.sqrt(5),0], atol=1e-6)
    np.testing.assert_array_equal(bake(None,(0,1))[1,10,1:], [.5,.5])
    print('Vertex paint, tangent scale, strength and inverted bump verified')


if __name__ == '__main__':
    check()
