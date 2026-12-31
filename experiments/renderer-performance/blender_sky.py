"""Bake only the directional portal radiance, with no classroom geometry."""
import tempfile
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix


def portal_map(material, path, emission=None):
    src=material.node_tree
    studio=emission is not None
    if emission is None:
        emission=next(n for n in src.nodes if n.type=='EMISSION')
    hsv=emission.inputs['Color'].links[0].from_node
    curves=hsv.inputs['Color'].links[0].from_node
    sky=curves.inputs['Color'].links[0].from_node
    if (hsv.type,curves.type,sky.type,sky.sky_type)!=('HUE_SAT','CURVE_RGB','TEX_SKY','HOSEK_WILKIE'):
        raise ValueError('expected Classroom portal sky')
    scene=bpy.data.scenes.new('Portal probe')
    world=bpy.data.worlds.new('Portal')
    camera=bpy.data.cameras.new('Probe')
    obj=bpy.data.objects.new('Probe',camera)
    try:
        scene.world=world
        scene.collection.objects.link(obj)
        scene.camera=obj
        camera.type='PANO'
        camera.panorama_type='EQUIRECTANGULAR'
        # Renderer longitude 0 looks along +X, increasing towards +Z, north +Y.
        obj.matrix_world=Matrix(((0,0,-1,0),(0,1,0,0),(1,0,0,0),(0,0,0,1)))
        world.use_nodes=True
        nodes=world.node_tree.nodes
        link=world.node_tree.links.new
        bg=next(n for n in nodes if n.type=='BACKGROUND')
        bg.inputs['Strength'].default_value=emission.inputs['Strength'].default_value
        mirror=nodes.new('ShaderNodeVectorMath')
        mirror.operation='MULTIPLY'
        mirror.inputs[1].default_value=(1,1,1) if studio else (-1,1,1)
        link(nodes.new('ShaderNodeTexCoord').outputs['Generated'],mirror.inputs[0])
        model=nodes.new('ShaderNodeTexSky')
        model.sky_type=sky.sky_type
        for k in ('turbidity','ground_albedo','sun_direction'):
            setattr(model,k,getattr(sky,k))
        link(mirror.outputs[0],model.inputs[0])
        tone=nodes.new('ShaderNodeRGBCurve')
        tone.mapping.initialize()
        for a,b in zip(curves.mapping.curves,tone.mapping.curves):
            b.points[0].location=a.points[0].location
            b.points[-1].location=a.points[-1].location
            for point in list(a.points)[1:-1]:
                b.points.new(*point.location).handle_type=point.handle_type
        tone.mapping.update()
        tone.inputs['Fac'].default_value=curves.inputs['Fac'].default_value
        link(model.outputs[0],tone.inputs['Color'])
        sat=nodes.new('ShaderNodeHueSaturation')
        for key in ('Hue','Saturation','Value','Fac'):
            sat.inputs[key].default_value=hsv.inputs[key].default_value
        link(tone.outputs[0],sat.inputs['Color'])
        link(sat.outputs[0],bg.inputs['Color'])
        scene.render.engine='CYCLES'
        scene.cycles.samples=2
        scene.cycles.use_denoising=False
        scene.render.resolution_x=512
        scene.render.resolution_y=256
        scene.render.resolution_percentage=100
        scene.render.image_settings.file_format='OPEN_EXR'
        scene.render.image_settings.color_depth='32'
        with tempfile.TemporaryDirectory() as tmp:
            scene.render.filepath=str(Path(tmp)/'sky.exr')
            bpy.ops.render.render(scene=scene.name,write_still=True)
            image=bpy.data.images.load(scene.render.filepath,check_existing=False)
            data=np.empty(512*256*4,np.float32)
            image.pixels.foreach_get(data)
            bpy.data.images.remove(image)
        rgb=data.reshape(256,512,4)[:,:,:3]
        mean=rgb.mean(axis=(0,1))
        print('portal mean',mean,'range',rgb.min(),rgb.max())
        if not np.isfinite(rgb).all() or mean.min()<=0:
            raise ValueError('invalid portal radiance')
        with path.open('wb') as f:
            f.write(b'PF\n512 256\n-1.0\n')
            rgb.astype('<f4').tofile(f)
        return mean
    finally:
        bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.cameras.remove(camera)
        bpy.data.scenes.remove(scene)
        bpy.data.worlds.remove(world)
