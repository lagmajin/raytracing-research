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

# Linear Overlay + Bright/Contrast before glossy evaluation.
import numpy as np
from blender_studio import uv_graph
from mathutils import Matrix
mesh=bpy.data.meshes.new('paint test')
mesh.from_pydata([(0,0,0),(1,0,0),(0,1,0)],[],[(0,1,2)])
layer=mesh.uv_layers.new()
for loop,coord in zip(layer.data,[(0,0),(1,0),(0,1)]):
    loop.uv=coord
paint=mesh.color_attributes.new('ink','FLOAT_COLOR','CORNER')
for loop in paint.data:
    loop.color=(.25,.5,.75,1)
attr=nodes.new('ShaderNodeAttribute')
attr.attribute_name='ink'
bright=nodes.new('ShaderNodeBrightContrast')
bright.inputs['Bright'].default_value=.1
tree.links.new(attr.outputs['Color'],bright.inputs['Color'])
overlay=nodes.new('ShaderNodeMix')
overlay.data_type='RGBA'
overlay.blend_type='OVERLAY'
overlay.inputs[0].default_value=1
tree.links.new(bright.outputs[0],overlay.inputs[6])
tree.links.new(attr.outputs['Color'],overlay.inputs[7])
sink=nodes.new('ShaderNodeBsdfDiffuse')
tree.links.new(overlay.outputs[2],sink.inputs['Color'])
evaluate,_=uv_graph(8,False,(mesh,0,None,Matrix.Identity(3)))
np.testing.assert_allclose(evaluate(sink.inputs['Color'])[1,1],[.175,.6,.925],atol=1e-6)
print('Layered linear color passed')

# Non-integral reductions sample the center in linear space.
from blender_studio import filtered_uv
test_image=nodes.new('ShaderNodeTexImage')
test_image.image=bpy.data.images.new('center',3,3,float_buffer=True)
pixels=np.zeros((3,3,4),dtype='f')
pixels[:,1,:3]=1
pixels[:,:,3]=1
test_image.image.pixels.foreach_set(pixels.ravel())
np.testing.assert_allclose(filtered_uv(test_image,2,True),.25,atol=1e-6)
print('Nonintegral UV filtering passed')

# A missing paint layer is black before Bright/Contrast, not a graph failure.
attr.attribute_name='absent_paint'
evaluate,_=uv_graph(8,False,(mesh,0,None,Matrix.Identity(3)),True,missing_black=True)
np.testing.assert_allclose(evaluate(overlay.inputs[6]),.1,atol=1e-6)
np.testing.assert_allclose(evaluate(sink.inputs['Color']),0,atol=1e-6)
print('Absent paint through static color graph passed')

from pathlib import Path
from tempfile import TemporaryDirectory
from blender_studio import pack_gaussian_filter, share_identical_maps

with TemporaryDirectory() as tmp:
    lamp=Path(tmp)/'test.wfl'
    rows=['0 '*15+'0']*10
    lamp.write_text('9\n'+'\n'.join(rows[:9]))
    assert not pack_gaussian_filter(lamp,1.5)
    lamp.write_text('10\n'+'\n'.join(rows))
    assert pack_gaussian_filter(lamp,1.5)
    assert not pack_gaussian_filter(lamp,2)
    row=lamp.read_text().splitlines()[10].split()
    assert row[7]=='-1834' and row[11]=='1.5'
    scene=Path(tmp)/'test.rt'
    scene.write_text(''.join(f'albedo-map {i} {i}.pfm\n' for i in range(3)))
    for i in range(3):
        (Path(tmp)/f'{i}.pfm').write_bytes(bytes([i%2]))
    assert share_identical_maps(scene)==1
    assert scene.read_text().splitlines()==['albedo-map 0 0.pfm','albedo-map 1 1.pfm','albedo-map 2 0.pfm']
    assert share_identical_maps(scene)==0

    from blender_studio import constant_tiles
    import numpy as np
    atlas=np.zeros((4,4,3),dtype='<f4')
    atlas[:2,:2]=[.4,.01,0]
    def descriptor(full=False):
        path=Path(tmp)/'tiles.pfm'
        path.write_bytes(b'PF\n4 4\n-1.0\n'+atlas.tobytes())
        return np.array(descriptor_values(path,full))
    def descriptor_values(path,full):
        return [float(v) for v in constant_tiles(path,full).split()]
    assert np.allclose(descriptor(),[.25,.4,.01])
    atlas[3,3,1]=.1
    assert np.allclose(descriptor(),[.125,.4,3/255])
    assert np.allclose(descriptor(True),[.125,.4,.01])
    atlas[1,1,0]=.41
    assert np.all(descriptor()==1)
    atlas[:2,:2]=[.5,.5,1]
    assert np.all(descriptor()==1)
    print('Constant tile extraction and fallback passed')

    from blender_studio import pack_studio_tiles, pack_mix_normals
    for peak,code,scale in [(0.0,'.9921875',4064),(1/32,'.9921875',4064),(.5,'.984375',254),(.51,'.96875',None)]:
        extra=np.full((1,3,3),.5,dtype='f')
        expected=np.array([-peak,0,peak])
        extra[0,:,1]=(1+expected)/2
        original=extra.copy()
        assert pack_mix_normals(extra)==code
        if scale:
            q=np.rint(extra[0,:,1]*255)
            assert q[1]==128 and np.max(abs((q-128)/scale-expected))<=.501/scale
            assert np.array_equal(original[:,:,0],extra[:,:,0])
        else:
            assert np.array_equal(original,extra)
    def packed(tag,boost=False):
        path=Path(tmp)/'map.pfm'
        path.write_bytes(b'PF\n4 4\n-1.0\n'+atlas.tobytes())
        scene.write_text(f'material mapStudio1 diffuse {tag} 1 1\nalbedo-map mapStudio1 map.pfm\n')
        counts=pack_studio_tiles(scene,True,boost)
        return counts,np.fromfile(path,'<f4',offset=12).reshape(4,4,3)
    atlas.fill(0)
    atlas[:2,2:]=[1,0,.45]
    atlas[2:,2:]=[.2,.6,.9]
    counts,output=packed('0.125')
    assert counts=={'.625':1} and np.allclose(output[:2,2:],[.9,.2,.6])
    for boost,marker in [(8,'.9375'),(16,'.96875')]:
        counts,boosted=packed('0.125',boost)
        assert counts=={marker:1} and np.array_equal(output,boosted)
        assert scene.read_text().split()[3]==marker
    atlas[2:,2:]=0
    atlas[:2,2:]=[.75,.3,.4]
    atlas[:2,:2]=[.15,1,0]
    atlas[0,1,0]=.6
    counts,output=packed('1')
    assert counts=={'.5':1} and np.array_equal(output[:2,2:,0],atlas[:2,:2,0])
    atlas[2,2,0]=.1
    assert packed('1')[0]=={}
    print('Packed roughness, tint and nonzero auxiliary fallback passed')
