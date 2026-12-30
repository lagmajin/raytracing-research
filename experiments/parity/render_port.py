"""Secondary ports. Offline geometry from pack_authored, linear RGB output."""
import json
from pathlib import Path
import sys
import numpy as np

name = sys.argv[-1]
base = Path('out/authored')
data = json.loads((base/f'{name}-bridge.json').read_text())
geometry = np.load(base/f'{name}-bridge.npz')
eye,target,up = np.array(data['cam'][:9]).reshape(3,3)
fov = data['cam'][-1]
out = base/f'{name}-port.exr'


def objects():
    for key in data['keys']:
        yield key,geometry[key],geometry.get('uv_'+key)
    for key,values in data['panels']:
        p,u,v = np.array(values).reshape(3,3)
        yield key,np.array([p,p+u,p+v,p+u,p+u+v,p+v],dtype='f'),None


def blender():
    import bpy
    from mathutils import Matrix,Vector
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s=bpy.context.scene
    prefs=bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type='OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use=d.type=='OPTIX'
    assert any(d.use for d in prefs.devices)
    s.render.engine='CYCLES'
    s.cycles.device='GPU'
    s.cycles.samples=16
    s.cycles.max_bounces=4
    s.cycles.seed=42
    s.cycles.use_adaptive_sampling=s.cycles.use_denoising=False
    s.render.resolution_x,s.render.resolution_y,s.render.resolution_percentage=1920,1080,100
    cam=bpy.data.cameras.new('camera')
    cam.angle=np.deg2rad(fov)
    s.camera=bpy.data.objects.new('camera',cam)
    s.collection.objects.link(s.camera)
    z=Vector(eye-target).normalized()
    x=Vector(up).cross(z).normalized()
    s.camera.matrix_world=Matrix((x,z.cross(x),z)).transposed().to_4x4()
    s.camera.location=eye
    for key,verts,uv in objects():
        m=bpy.data.meshes.new(key)
        n=len(verts)
        m.vertices.add(n)
        m.vertices.foreach_set('co',verts.ravel())
        m.loops.add(n)
        m.loops.foreach_set('vertex_index',np.arange(n,dtype='i'))
        m.polygons.add(n//3)
        m.polygons.foreach_set('loop_start',np.arange(0,n,3,dtype='i'))
        m.update()
        s.collection.objects.link(bpy.data.objects.new(key,m))
        mat=bpy.data.materials.new(key)
        mat.use_nodes=True
        nodes=mat.node_tree.nodes
        kind,*vals=data['materials'][key]
        color=list(map(float,vals[:3]))
        shader=nodes.new({'light':'ShaderNodeEmission','glass':'ShaderNodeBsdfGlass',
                          'mirror':'ShaderNodeBsdfAnisotropic','ggx':'ShaderNodeBsdfAnisotropic',
                          'diffuse':'ShaderNodeBsdfDiffuse'}[kind])
        shader.inputs['Color'].default_value=(*color,1)
        if kind=='glass':
            shader.inputs['IOR'].default_value=float(vals[3])
        if kind in ('ggx','mirror','glass'):
            shader.inputs['Roughness'].default_value=float(vals[3])**.5 if kind=='ggx' else 0
        if uv is not None:
            m.uv_layers.new().data.foreach_set('uv',uv.ravel())
            texture=nodes.new('ShaderNodeTexImage')
            with open(data['maps'][key],'rb') as file:
                assert file.readline().strip()==b'PF'
                w,h=map(int,file.readline().split())
                assert float(file.readline())==-1
                pixels=np.ones((h,w,4),dtype='f')
                pixels[:,:,:3]=np.fromfile(file,dtype='<f4').reshape(h,w,3)
            image=bpy.data.images.new(key,w,h,float_buffer=True)
            image.pixels.foreach_set(pixels.ravel())
            texture.image=image
            mat.node_tree.links.new(texture.outputs['Color'],shader.inputs['Color'])
        mat.node_tree.links.new(shader.outputs[0],nodes.get('Material Output').inputs[0])
        m.materials.append(mat)
    s.render.image_settings.file_format='OPEN_EXR'
    s.render.image_settings.color_depth='32'
    s.render.filepath=str(out.resolve())
    bpy.ops.render.render(write_still=True)


def mitsuba():
    import mitsuba as mi
    mi.set_variant('cuda_ad_rgb')
    def rgb(x):
        return dict(type='rgb',value=list(map(float,x)))
    def bitmap(x):
        return dict(type='bitmap',bitmap=mi.Bitmap(np.ascontiguousarray(x,dtype='f')),raw=True)
    camera=dict(type='perspective',fov=fov,fov_axis='x',
        to_world=mi.ScalarTransform4f().look_at(origin=eye,target=target,up=up),
        film=dict(type='hdrfilm',width=1920,height=1080,rfilter=dict(type='box')))
    if name=='junkshop':
        _,r,d=map(float,Path('out/interiors/studio/normal.wfl').read_text().splitlines()[0].split())
        camera.update(type='thinlens',aperture_radius=r,focus_distance=d)
    else:
        camera.update(type='thinlens',aperture_radius=.006,focus_distance=7.9592)
    scene=dict(type='scene',sensor=camera,integrator=dict(type='path',max_depth=5,hide_emitters=name=='junkshop'))
    for i,a in enumerate(data['points']):
        scene[f'point{i}']=dict(type='point',position=a[:3],intensity=rgb(a[3:]))
    if name=='junkshop':
        scene['env']=dict(type='constant',radiance=rgb([.002,.003,.006]))
    else:
        scene['env']=dict(type='envmap',filename='out/classroom/fixture.sky.pfm',scale=.56)
    for i,(key,verts,uv) in enumerate(objects()):
        props=mi.Properties()
        kind,*values=data['materials'][key]
        color=rgb(values[:3]) if kind!='materialx' else rgb([2.42,1.92,1.52])
        emission=color if kind in ('materialx','light') else None
        rough=float(values[3]) if kind in ('ggx','varnish') else .45
        metal=1. if kind=='ggx' else 0.
        if key in data['maps']:
            pixels=np.asarray(mi.Bitmap(data['maps'][key])).copy()
            if name=='junkshop' and kind!='glass':
                h,w=pixels.shape[0]//2,pixels.shape[1]//2
                rough,metal=map(float,pixels[h:,:w,:2].mean((0,1)))
                if pixels[:h,w:].max()>0:
                    emission=bitmap(4*pixels[:h,w:])
                pixels=pixels[:h,:w]
            color=bitmap(pixels)
        if emission is not None:
            props['emitter']=mi.load_dict(dict(type='area',radiance=emission))
        if kind=='glass':
            bsdf=dict(type='dielectric',int_ior=float(values[3]))
        elif kind in ('materialx','light'):
            bsdf=dict(type='diffuse',reflectance=0.)
        else:
            bsdf=dict(type='principled',base_color=color,roughness=max(.03,rough),
                      metallic=metal,clearcoat=.4 if kind=='varnish' else 0.)
        props['bsdf']=mi.load_dict(bsdf)
        mesh=mi.Mesh('part'+str(i),len(verts),len(verts)//3,props,has_vertex_texcoords=uv is not None)
        params=mi.traverse(mesh)
        params['vertex_positions']=verts.ravel()
        params['faces']=np.arange(len(verts),dtype='uint32')
        if uv is not None:
            uv[:,1]=1-uv[:,1]
            params['vertex_texcoords']=uv.ravel()
        params.update()
        scene[f'part{i}']=mesh
    mi.Bitmap(mi.render(mi.load_dict(scene),spp=16,seed=42)).write(str(out))


if name=='kitchen':
    blender()
else:
    mitsuba()
