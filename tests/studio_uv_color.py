"""Standalone Blender regression for the UV bake and glass atlas."""
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'experiments/renderer-performance'))
from blender_studio import dielectric_map
from blender_uv_color import bake_uv, uv_color, uv_layers

material = bpy.data.materials.new('uv-test')
material.use_nodes = True
tree = material.node_tree
add = tree.nodes.new
link = tree.links.new
output = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
shader = add('ShaderNodeBsdfDiffuse')
tex = add('ShaderNodeTexImage')
tex.image = bpy.data.images.new('test image', 8, 8, float_buffer=True)
tex.image.generated_color = (.2, .4, .6, 1)
tex.image.pixels.foreach_set(np.tile(np.array([.2,.4,.6,1],dtype='f'),64))
tex.image.update()
adjust = add('ShaderNodeHueSaturation')
link(tex.outputs['Color'], adjust.inputs['Color'])
link(adjust.outputs[0], shader.inputs['Color'])
link(shader.outputs[0], output.inputs['Surface'])
scene = bpy.context.scene
assert uv_color(material) == shader.name
rgb = bake_uv(material, shader.name, 16)
assert bpy.context.scene == scene
np.testing.assert_allclose(rgb.mean(axis=(0,1)), [.2,.4,.6], atol=.002)
bump = add('ShaderNodeBump')
link(tex.outputs['Color'], bump.inputs['Height'])
link(bump.outputs['Normal'], shader.inputs['Normal'])
bump.invert = True
_, heights, params = uv_layers(material, shader.name)
assert params[1] < 0
np.testing.assert_allclose(heights[250,250], [.2,.4,.6], atol=.002)
coord = add('ShaderNodeTexCoord')
link(coord.outputs['Generated'], tex.inputs['Vector'])
assert uv_color(material) is None
tree.links.remove(tex.inputs['Vector'].links[0])
glass = add('ShaderNodeBsdfGlass')
glass.inputs['Roughness'].default_value = .25
link(glass.outputs[0], output.inputs['Surface'])
bump = add('ShaderNodeBump')
link(tex.outputs[0], bump.inputs['Height'])
link(bump.outputs[0], glass.inputs['Normal'])
with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)/'glass.pfm'
    assert dielectric_map(material, path, 8).startswith('glass ')
    with path.open('rb') as fp:
        for _ in range(3):
            fp.readline()
        packed = np.fromfile(fp,'<f4').reshape(8,8,3)
        np.testing.assert_allclose(packed[:,:,0], .25)
        np.testing.assert_allclose(packed[:,:,1:], .5)
print('UV color and dielectric maps passed')
