"""Mitsuba CUDA or Blender OptiX adapter for prepare.py output."""
from pathlib import Path
import sys
import numpy as np

folder, engine, samples = sys.argv[-3:]
folder = Path(folder)
data = np.load(folder/'mesh.npz')
tri = data['tri']
origin, target, up = data['camera'][:9].reshape(3,3)
angle = data['camera'][-1]
c, u, v = data['panel']
lamp = np.array([[c,c+u,c+v],[c+u,c+u+v,c+v]],dtype='f')
spp = int(samples)
if engine == 'mi':
    import mitsuba as mi
    mi.set_variant('cuda_ad_rgb')

    def mesh(name, t, props):
        obj = mi.Mesh(name, t.size//3, len(t), props)
        params = mi.traverse(obj)
        params['vertex_positions'] = t.ravel()
        params['faces'] = np.arange(t.size//3, dtype='uint32')
        params.update()
        return obj

    clay = mi.Properties()
    clay['bsdf'] = mi.load_dict(dict(type='twosided',material=dict(type='diffuse',reflectance=.6)))
    light = mi.Properties()
    light['emitter'] = mi.load_dict(dict(type='area',radiance=45.))
    scene = mi.load_dict(dict(type='scene', clay=mesh('room',tri,clay), panel=mesh('panel',lamp,light),
        integrator=dict(type='path',max_depth=2),
        sensor=dict(type='perspective',fov=float(angle),fov_axis='x',
            to_world=mi.ScalarTransform4f().look_at(origin=origin,target=target,up=up),
            film=dict(type='hdrfilm',width=960,height=540,rfilter=dict(type='box')))))
    image = np.asarray(mi.render(scene,spp=spp,seed=113 if spp>8 else 42))
elif engine == 'cycles':
    import bpy
    from mathutils import Matrix, Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    prefs = bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = d.type == 'OPTIX'
    assert any(d.use for d in prefs.devices)
    s.render.engine = 'CYCLES'
    s.cycles.device = 'GPU'
    s.cycles.samples = spp
    s.cycles.seed = 42
    s.cycles.use_adaptive_sampling = False
    s.cycles.use_denoising = False
    s.cycles.max_bounces = 0
    s.cycles.pixel_filter_type = 'BOX'
    s.render.resolution_percentage = 100
    s.render.resolution_x, s.render.resolution_y = 960,540
    cam = bpy.data.cameras.new('pinhole')
    cam.angle = np.deg2rad(angle)
    s.camera = bpy.data.objects.new('camera',cam)
    s.collection.objects.link(s.camera)
    z = Vector(origin-target).normalized()
    x = Vector(up).cross(z).normalized()
    s.camera.matrix_world = Matrix((x,z.cross(x),z)).transposed().to_4x4()
    s.camera.location = origin
    for name,t in [('room',tri),('panel',lamp)]:
        m = bpy.data.meshes.new(name)
        n = t.size//3
        m.vertices.add(n)
        m.vertices.foreach_set('co',t.ravel())
        m.loops.add(n)
        m.loops.foreach_set('vertex_index',np.arange(n,dtype='i'))
        m.polygons.add(len(t))
        m.polygons.foreach_set('loop_start',np.arange(0,n,3,dtype='i'))
        m.update()
        obj = bpy.data.objects.new(name,m)
        s.collection.objects.link(obj)
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        shader = nodes.new('ShaderNodeEmission' if name=='panel' else 'ShaderNodeBsdfDiffuse')
        if name=='panel':
            shader.inputs['Strength'].default_value = 45
        else:
            shader.inputs['Color'].default_value = (.6,.6,.6,1)
        mat.node_tree.links.new(shader.outputs[0],nodes.get('Material Output').inputs[0])
        m.materials.append(mat)
    s.render.image_settings.file_format = 'OPEN_EXR'
    s.render.image_settings.color_depth = '32'
    s.render.filepath = str((folder/'cycles.exr').resolve())
    bpy.ops.render.render(write_still=True)
    image = np.array(bpy.data.images.load(s.render.filepath).pixels[:],dtype='f').reshape(540,960,4)[::-1,:,:3]
else:
    raise ValueError(engine)
np.save(folder/f'{engine}{spp}.npy', image)
