"""Run with the Blender 4.3 Python environment."""
import bpy
from blender_surface import surface

m=bpy.data.materials.new('Material graph test')
m.use_nodes=True
tree=m.node_tree
nodes=tree.nodes
p=next(n for n in nodes if n.type=='BSDF_PRINCIPLED')
nodes.new('ShaderNodeBsdfGlass')  # disconnected closure must have no effect
p.inputs['Roughness'].default_value=.5
assert surface(m)[0].startswith('varnish ')
p.inputs['Transmission Weight'].default_value=1
p.inputs['IOR'].default_value=1.5
assert surface(m)[0].endswith(' 1.5')
p.inputs['Transmission Weight'].default_value=0
p.inputs['Metallic'].default_value=1
value=nodes.new('ShaderNodeValue')
value.outputs[0].default_value=.75
tree.links.new(value.outputs[0],p.inputs['Roughness'])
image=nodes.new('ShaderNodeTexImage')
image.image=bpy.data.images.new('sample',2,2)
mix=nodes.new('ShaderNodeMix')
mix.data_type='RGBA'
mix.blend_type='MULTIPLY'
mix.inputs[0].default_value=1
mix.inputs[7].default_value=(.25,.5,1,1)
tree.links.new(image.outputs['Color'],mix.inputs[6])
tree.links.new(mix.outputs[2],p.inputs['Base Color'])
assert surface(m)==('ggx 0.25 0.5 1 0.5625',image.image),surface(m)
mix.blend_type='OVERLAY'
assert surface(m) is None
from blender_detail import detail

noise=nodes.new('ShaderNodeTexNoise')
noise.inputs['Scale'].default_value=37
noise.inputs['Detail'].default_value=3
ramp=nodes.new('ShaderNodeValToRGB')
ramp.color_ramp.elements[0].color=(.25,.5,.75,1)
tree.links.new(noise.outputs['Fac'],ramp.inputs['Fac'])
tree.links.new(ramp.outputs['Color'],p.inputs['Base Color'])
bump=nodes.new('ShaderNodeBump')
bump.inputs['Strength'].default_value=.5
bump.inputs['Distance'].default_value=.125
tree.links.new(noise.outputs['Fac'],bump.inputs['Height'])
tree.links.new(bump.outputs['Normal'],p.inputs['Normal'])
graph=detail(m)
assert len(graph)==16 and graph[:2]==(37,3) and graph[4:7]==(.25,.5,.75)
assert graph[14]==.0625
bump.invert=True
assert detail(m)[14]==-.0625
from io import StringIO
from blender_lut import record

# Two chained ramps with an interior point, and an independent UV map.
second=nodes.new('ShaderNodeValToRGB')
second.color_ramp.interpolation='EASE'
second.color_ramp.elements.new(.75).color=(1,.25,.5,1)
tree.links.new(ramp.outputs[0],second.inputs[0])
tree.links.new(second.outputs[0],p.inputs['Base Color'])
tree.links.new(image.outputs['Color'],p.inputs['Roughness'])
image.image.pixels[:]=[.25,.25,.25,1]*2+[.75,.75,.75,1]*2
p.inputs['Anisotropic'].default_value=.4
buf=StringIO()
record(buf,m,'probe')
rows=buf.getvalue().splitlines()
assert len(rows)==3+256+128*128
assert abs(float(rows[1].split()[1])-.4)<1e-5
assert list(map(float,rows[2].split()))[:2]==[1,1]
for i in (0,73,152,255):
    a=ramp.color_ramp.evaluate(i/255)
    expected=second.color_ramp.evaluate(.2126*a[0]+.7152*a[1]+.0722*a[2])
    actual=list(map(float,rows[3+i].split()))
    assert max(abs(x-y) for x,y in zip(actual[:3],expected[:3]))<1e-5
assert float(rows[259].split()[0])>float(rows[-1].split()[0])
print('Principled, chained ramps, UV roughness, anisotropy and bump passed')
