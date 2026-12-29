"""Bake the supported Principled subset into a four-quadrant linear atlas."""
import math
import numpy as np
from mathutils import Vector
from blender_surface import source


def studio_lights(scene, camera, graph, path):
    dof=camera.data.dof
    radius=camera.data.lens/(2000*dof.aperture_fstop*scene.unit_settings.scale_length) if dof.use_dof else 0
    focus=dof.focus_distance
    if dof.focus_object:
        axis=camera.matrix_world.to_quaternion()@Vector((0,0,-1))
        focus=(dof.focus_object.matrix_world.translation-camera.matrix_world.translation).dot(axis)
    lights=[]
    for inst in graph.object_instances:
        obj=inst.object
        if obj.type!='LIGHT' or obj.hide_render or not inst.show_self or obj.data.energy<=0:
            continue
        lamp=obj.data
        if lamp.type not in ('AREA','POINT') or lamp.use_nodes:
            continue
        p=inst.matrix_world.translation
        u=v=Vector((0,0,0))
        point=lamp.type=='POINT'
        scale=4*math.pi
        if not point:
            mat=inst.matrix_world.to_3x3()
            u=mat@Vector((lamp.size,0,0))
            v=mat@Vector((0,-(lamp.size_y if lamp.shape in ('RECTANGLE','ELLIPSE') else lamp.size),0))
            scale=math.pi*u.cross(v).length
        if scale>0:
            lights.append([*p,int(point),*u,0,*v,0,*(Vector(lamp.color)*(lamp.energy/scale)),lamp.shadow_soft_size if point else 0])
    print('studio sources',len(lights),'points',sum(l[3] for l in lights),'radius',radius,'focus',focus)
    with path.open('w') as f:
        print(len(lights),radius,focus,file=f)
        if lights:
            lights[0][7]=dof.aperture_blades
            lights[0][11]=dof.aperture_rotation
        for l in lights:
            print(*l,file=f)


def image_pixels(node):
    if not node or node.type!='TEX_IMAGE' or not node.image:
        raise ValueError('expected image')
    img=node.image
    w,h=img.size
    data=np.empty(w*h*4,dtype=np.float32)
    img.pixels.foreach_get(data)
    y,x=(np.arange(512)*n//512 for n in (h,w))
    return data.reshape(h,w,4)[y[:,None],x,:3].clip(0,1)


def studio_map(material,path):
    nodes=material.node_tree.nodes
    p=next((n for n in nodes if n.type=='BSDF_PRINCIPLED'),None)
    if not p:
        return False
    s=p.inputs['Base Color']
    n=source(s)
    try:
        if n and n.type=='MIX' and n.data_type=='RGBA' and n.blend_type=='MIX':
            ramp=source(n.inputs[0])
            if not ramp or ramp.type!='VALTORGB' or len(ramp.color_ramp.elements)!=2:
                return False
            lo,hi=ramp.color_ramp.elements
            x=image_pixels(source(ramp.inputs[0]))@np.array([.2126,.7152,.0722],dtype='f')
            t=np.clip((x-lo.position)/max(1e-6,hi.position-lo.position),0,1)
            f=(lo.color[0]*(1-t)+hi.color[0]*t)[...,None]
            base=image_pixels(source(n.inputs[6]))*(1-f)+np.array(n.inputs[7].default_value[:3])*f
        elif n:
            base=image_pixels(n)
        else:
            return False
    except ValueError:
        return False
    atlas=np.zeros((1024,1024,3),dtype='<f4')
    atlas[512:,:512]=base
    emit=next((n for n in nodes if n.type=='EMISSION'),None)
    if emit and source(emit.inputs[0]):
        atlas[512:,512:]=image_pixels(source(emit.inputs[0]))*(emit.inputs[1].default_value/4)
    for i,key in enumerate(('Roughness','Metallic','Subsurface Weight')):
        sock=p.inputs[key]
        node=source(sock)
        atlas[:512,:512,i]=image_pixels(node)[...,0] if node and node.type=='TEX_IMAGE' else sock.default_value
    if p.inputs['Subsurface Weight'].default_value>0:
        # Approximate chromatic diffusion in UV space without wrapping chart borders.
        blur=base.copy()
        for step in range(6):
            pad=np.pad(blur,((1,1),(1,1),(0,0)),mode='edge')
            blur=(4*blur+pad[1:-1,2:]+pad[1:-1,:-2]+pad[2:,1:-1]+pad[:-2,1:-1])/8
            for channel,stop in enumerate((5,2,0)):
                if step==stop:
                    atlas[:512,512:,channel]=blur[...,channel]
    with path.open('wb') as f:
        f.write(b'PF\n1024 1024\n-1.0\n')
        atlas.clip(0,1).tofile(f)
    return True
