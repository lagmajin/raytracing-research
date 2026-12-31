"""Exercise Studio UV and prefilter rules using standalone bpy, without assets."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'experiments/renderer-performance'))
from blender_studio import active_uv, image_pixels, studio_map


def check():
    material = bpy.data.materials.new('prefilter-test')
    material.use_nodes = True
    tree = material.node_tree
    tex = tree.nodes.new('ShaderNodeTexImage')
    coord = tree.nodes.new('ShaderNodeTexCoord')
    mapping = tree.nodes.new('ShaderNodeMapping')
    assert active_uv(tex)
    tree.links.new(mapping.outputs[0], tex.inputs['Vector'])
    assert not active_uv(tex)
    tree.links.new(coord.outputs['UV'], mapping.inputs[0])
    assert active_uv(tex)
    mapping.inputs['Scale'].default_value[0] = 2
    assert not active_uv(tex)
    mapping.inputs['Scale'].default_value[0] = 1
    tree.links.new(coord.outputs['Generated'], mapping.inputs[0])
    assert not active_uv(tex)
    tree.links.new(coord.outputs['UV'], tex.inputs['Vector'])
    assert active_uv(tex)

    for linear in (False, True):
        img = bpy.data.images.new('stripes', width=8, height=4, float_buffer=linear)
        tex.image = img
        pixels = np.ones((4, 8, 4), dtype=np.float32)
        pixels[:, ::2, :3] = 128/255
        pixels[:, 1::2, :3] = 0
        img.pixels.foreach_set(pixels.ravel())
        expected = 128/255 if linear else ((128/255+.055)/1.055)**2.4
        np.testing.assert_allclose(image_pixels(tex, 2), expected, atol=1e-6)
        np.testing.assert_allclose(image_pixels(tex, 2, box=True), expected/2, atol=1e-6)
        np.testing.assert_array_equal(image_pixels(tex, 3, box=True), image_pixels(tex, 3))
        bpy.data.images.remove(img)

    # Exercise the actual atlas path. Unit normal (0,.6,.8) is encoded
    # as (.5,.8,.9); only X and Y survive in the spare tile.
    img = bpy.data.images.new('tangent', width=1, height=1, float_buffer=True)
    img.pixels.foreach_set(np.array([.5, .8, .9, 1], dtype=np.float32))
    tex.image = img
    surface = next(n for n in tree.nodes if n.type=='BSDF_PRINCIPLED')
    normal = tree.nodes.new('ShaderNodeNormalMap')
    tree.links.new(tex.outputs['Color'], surface.inputs['Base Color'])
    tree.links.new(tex.outputs['Color'], normal.inputs['Color'])
    tree.links.new(normal.outputs['Normal'], surface.inputs['Normal'])
    tree.links.new(coord.outputs['UV'], mapping.inputs[0])
    tree.links.new(mapping.outputs[0], tex.inputs['Vector'])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'tile.pfm'
        for scale, green in ((1, .8), (2, .5)):
            mapping.inputs['Scale'].default_value[0] = scale
            assert studio_map(material, path, box=True)
            with path.open('rb') as data:
                assert data.readline() == b'PF\n'
                assert data.readline().split() == [b'1024', b'1024']
                assert float(data.readline()) < 0
                row = np.fromfile(data, dtype='<f4', count=3072).reshape(-1, 3)
                np.testing.assert_allclose(row[512, 1:], [.5, green], atol=1e-6)
    bpy.data.images.remove(img)
    bpy.data.materials.remove(material)


if __name__ == '__main__':
    check()
    print('Studio mapping and linear prefilter passed')
