"""Exercise Studio UV and prefilter rules using standalone bpy, without assets."""
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'experiments/renderer-performance'))
from blender_studio import active_uv, image_pixels, studio_map, tangent_slopes


def check():
    # A height field has the same gradient in a rotated tangent basis.
    n=np.array([[0.,0.,1.]]*2)
    t=np.array([[1.,0.,0.],[0.,1.,0.]])
    for sign in (-1,1):
        x,y=tangent_slopes(n,t,np.array([2.,0.,1.]),np.array([1.,3.*sign,0.]),4.,8.)
        np.testing.assert_allclose(x,2.)
        np.testing.assert_allclose(y,2.)
    np.testing.assert_array_equal(tangent_slopes(n,t,t[0],t[0],1.,2.),np.zeros((2,2)))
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


def check_mix():
    from blender_studio import diffuse_gloss_mix
    mat = bpy.data.materials.new('test-mix')
    mat.use_nodes = True
    tree = mat.node_tree
    diffuse, glossy, mix, tex = [tree.nodes.new('ShaderNode'+kind) for kind in
                                 ('BsdfDiffuse','BsdfGlossy','MixShader','TexImage')]
    tex.image = bpy.data.images.new('swatch', width=8, height=8, float_buffer=True)
    tex.image.pixels.foreach_set(np.tile(np.array([.2,.4,.6,1],dtype='f'),64))
    tex.image.update()
    tree.links.new(tex.outputs[0], diffuse.inputs[0])
    tree.links.new(diffuse.outputs[0], mix.inputs[1])
    tree.links.new(glossy.outputs[0], mix.inputs[2])
    mix.inputs[0].default_value = .2
    glossy.distribution = 'GGX'
    glossy.inputs['Roughness'].default_value = .4
    glossy.inputs['Color'].default_value = (.8,.8,.8,1)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'mix.pfm'
        assert diffuse_gloss_mix(mix,path,8,True)
        with path.open('rb') as fp:
            for _ in range(3):
                fp.readline()
            atlas = np.fromfile(fp,'<f4').reshape(16,16,3)
        np.testing.assert_allclose(atlas[0,0], [.4,.2,0])
        np.testing.assert_allclose(atlas[0,8], [1,0,.265])
        np.testing.assert_allclose(atlas[8,0], [.2,.4,.6])
        glossy.distribution = 'MULTI_GGX'
        assert diffuse_gloss_mix(mix,path,8,True)
        with path.open('rb') as fp:
            for _ in range(3):
                fp.readline()
            multi = np.fromfile(fp,'<f4').reshape(16,16,3)
        np.testing.assert_allclose(multi[0,8], [1,0,.915])
        glossy.inputs['Color'].default_value = (1,0,0,1)
        assert not diffuse_gloss_mix(mix,path,8,True)


def check_textured_gloss():
    from blender_studio import glossy_image_map
    mat = bpy.data.materials.new('bare-surface')
    mat.use_nodes = True
    tree = mat.node_tree
    gloss = tree.nodes.new('ShaderNodeBsdfGlossy')
    tex = tree.nodes.new('ShaderNodeTexImage')
    tex.image = bpy.data.images.new('metal', width=8,height=8,float_buffer=True)
    tex.image.pixels.foreach_set(np.tile(np.array([.2,.4,.6,1],dtype='f'),64))
    tex.image.update()
    tree.links.new(tex.outputs['Color'],gloss.inputs['Color'])
    gloss.inputs['Roughness'].default_value = .17
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'metal.pfm'
        assert glossy_image_map(gloss,path,8,True,None)
        with path.open('rb') as fp:
            for _ in range(3):
                fp.readline()
            atlas = np.fromfile(fp,'<f4').reshape(16,16,3)
        np.testing.assert_allclose(atlas[0,0],[.17,1,0])
        np.testing.assert_allclose(atlas[8,0],[.2,.4,.6])
        gloss.distribution = 'BECKMANN'
        bump = tree.nodes.new('ShaderNodeBump')
        tree.links.new(tex.outputs['Color'],bump.inputs['Height'])
        tree.links.new(bump.outputs[0],gloss.inputs['Normal'])
        assert glossy_image_map(gloss,path,8,True,1.,beckmann=True)
        with path.open('rb') as fp:
            for _ in range(3):
                fp.readline()
            atlas = np.fromfile(fp,'<f4').reshape(16,16,3)
        np.testing.assert_allclose(atlas[0,8],[.75,.5,.5])
        tree.links.new(tex.outputs['Alpha'],gloss.inputs['Color'])
        assert not glossy_image_map(gloss,path,8,True,None)


def check_flat_lamp_metadata():
    from blender_studio import pack_window
    from mathutils import Vector

    window = (Vector((0,0,0)), Vector((0,1,1)), np.ones((4,8,3)), Vector((1,0,0)))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)/'lamps.wfl'
        for count, flat, occupied in [(8,True,False), (9,False,False),
                                      (9,True,True), (9,True,False)]:
            rows = [[0]*16 for _ in range(count)]
            if occupied:
                rows[8][11] = 3
            path.write_text(str(count)+' 0 0\n'+'\n'.join(' '.join(map(str,r)) for r in rows))
            assert pack_window(path,[window],2,flat_lamps=flat)
            lamps = path.read_text().splitlines()[1:]
            assert len(lamps)==count
            if count>=9:
                lane = list(map(float,lamps[8].split()))
                expected = (-1833,.5) if flat and not occupied else (0,rows[8][11])
                assert (lane[7],lane[11]) == expected


        # Distinguish a high-power shadowless panel from a local caster.
        rows = [[0]*16 for _ in range(6)]
        for i in (0,1):
            rows[i][3]=4*i
            rows[i][4]=rows[i][9]=1
            rows[i][12]=1+i
        path.write_text('6 0 0\n'+'\n'.join(' '.join(map(str,r)) for r in rows))
        assert pack_window(path,[window],local_panel=True)
        assert np.float32(path.read_text().splitlines()[6].split()[11])==2+1/256


def check_absorption():
    from blender_studio import weighted_diffuse, image_displacement
    m = bpy.data.materials.new('absorption-test')
    m.use_nodes = True
    mesh = bpy.data.meshes.new('empty')
    tree = m.node_tree
    out = next(n for n in tree.nodes if n.type == 'OUTPUT_MATERIAL')
    mix = tree.nodes.new('ShaderNodeMixShader')
    mix.inputs[0].default_value = .25
    diffuse = tree.nodes.new('ShaderNodeBsdfDiffuse')
    diffuse.inputs['Roughness'].default_value = 0
    image = tree.nodes.new('ShaderNodeTexImage')
    image.image = bpy.data.images.new('linear-test', 2, 2)
    link = tree.links.new
    link(image.outputs['Color'], diffuse.inputs['Color'])
    link(mix.outputs[0], out.inputs['Surface'])
    a = link(diffuse.outputs[0], mix.inputs[1])
    assert weighted_diffuse(m,mesh) == (image.image,.75,0)
    link(diffuse.outputs[0], mix.inputs[2])
    assert weighted_diffuse(m,mesh) is None
    tree.links.remove(a)
    assert weighted_diffuse(m,mesh) == (image.image,.25,0)
    disp = tree.nodes.new('ShaderNodeDisplacement')
    mul = tree.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    mul.inputs[1].default_value = .05
    disp.inputs['Scale'].default_value = .1
    link(image.outputs['Color'], mul.inputs[0])
    link(mul.outputs[0], disp.inputs['Height'])
    link(disp.outputs[0], out.inputs['Displacement'])
    np.testing.assert_allclose(image_displacement(m,image.image), (1.,.005))
    mul.use_clamp = True
    assert image_displacement(m,image.image) is None
    mul.use_clamp = False
    link(image.outputs['Alpha'], mul.inputs[0])
    assert image_displacement(m,image.image) is None
    link(image.outputs['Alpha'], diffuse.inputs['Color'])
    assert weighted_diffuse(m,mesh) is None


def check_portal_density():
    # Integrate the shader's angular PDF independently in slope space,
    # including masks that intersect only one row or one column.
    def rect(t):
        return t/np.sqrt(1+t*t)
    nodes,weights = np.polynomial.legendre.leggauss(24)
    for x0,x1,y0,y1 in [(-2,2,-2,2),(.1,.4,-1,2),(-2,-.3,.7,.9),(-.2,.3,-1,-.9)]:
        integral = mass = 0.
        for a,b in [(x0,min(0,x1)),(max(0,x0),x1)]:
            for c,d in [(y0,min(0,y1)),(max(0,y0),y1)]:
                if b<=a or d<=c:
                    continue
                w = [3,31,7,1][int(a>=0)+2*int(c>=0)]
                mass += w*(rect(b)-rect(a))*(rect(d)-rect(c))
                x = ((nodes+1)*(b-a)*.5+a)[:,None]
                y = (nodes+1)*(d-c)*.5+c
                dn = 1/np.sqrt(1+x*x+y*y)
                jac = dn*np.sqrt((1+x*x)*(1+y*y))
                integral += (b-a)*(d-c)*.25*w*(weights @ ((dn/jac)**3) @ weights)
        np.testing.assert_allclose(integral/mass,1,atol=1e-10,rtol=0)


def check_masked_portal():
    from blender_studio import portal_weights
    probe = np.ones((64,128,3))
    for axis in range(3):
        for side in (-1,1):
            code = -portal_weights(probe,axis,side)
            assert code == (1<<21)-1 and np.float32(code) == code
    assert portal_weights(probe*0,0,1) == .5
    probe[:32] *= 4
    code = -portal_weights(probe,0,1)
    assert [(code>>(5*i))&31 for i in range(4)] == [31,31,8,8]


if __name__ == '__main__':
    check_flat_lamp_metadata()
    check()
    check_mix()
    check_textured_gloss()
    check_absorption()
    check_masked_portal()
    check_portal_density()
    print('Studio mapping and linear prefilter passed')
