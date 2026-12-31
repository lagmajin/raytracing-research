"""Bake the supported Principled subset into a four-quadrant linear atlas."""
import math
import numpy as np
from mathutils import Vector
from blender_surface import coating, source


def camera_glass(material):
    """Extract the camera branch of the shadow/reflection bypass.

    Approximate the interface with smooth glass. Do not infer transmission
    from an arbitrary Mix Shader or from an unconnected Principled node.
    """
    output=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                 and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    mix=source(output.inputs['Surface']) if output else None
    if not mix or mix.type!='MIX_SHADER' or mix.mute:
        return None
    gate,glass,clear=map(source,mix.inputs)
    if (not gate or gate.type!='MATH' or gate.operation!='MAXIMUM' or gate.mute or
            not glass or glass.type!='BSDF_PRINCIPLED' or glass.mute or
            not clear or clear.type!='BSDF_TRANSPARENT' or clear.mute):
        return None
    inputs=gate.inputs[:2]
    if not all(source(s) and source(s).type=='LIGHT_PATH' for s in inputs):
        return None
    if {s.links[0].from_socket.identifier for s in inputs}!={'Is Shadow Ray','Is Reflection Ray'}:
        return None
    for key,expected in [('Metallic',0),('Alpha',1),('Transmission Weight',1)]:
        socket=glass.inputs[key]
        if socket.is_linked or socket.default_value!=expected:
            return None
    tint=glass.inputs['Base Color']
    ior=glass.inputs['IOR']
    if tint.is_linked or ior.is_linked or not 1<=ior.default_value<=4:
        return None
    return coating('glass',tint.default_value[:3],ior.default_value),None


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


def image_pixels(node,size=512,box=False):
    if not node or node.type!='TEX_IMAGE' or not node.image:
        raise ValueError('expected image')
    img=node.image
    w,h=img.size
    if not w or not h:
        raise ValueError('empty image')
    data=np.empty(w*h*4,dtype=np.float32)
    img.pixels.foreach_get(data)
    if box and w%size==0 and h%size==0 and (w>size or h>size):
        # Convert before averaging. Use strips to bound temporary storage
        # even for 4K sources. Nonintegral ratios retain the legacy sampler.
        result=np.empty((size,size,3),dtype=np.float32)
        sx,sy=w//size,h//size
        source_rows=data.reshape(h,w,4)
        lut=None
        if not img.is_float and img.colorspace_settings.name=='sRGB':
            # Blender expands byte pixels by multiplication with float32(1/255).
            lut=linear_rgb(img,np.arange(256,dtype='f')*np.float32(1/255))
        step=max(1,262144//(sy*w))
        for y0 in range(0,size,step):
            y1=min(size,y0+step)
            rows=source_rows[y0*sy:y1*sy,:,:3]
            if lut is not None:
                rows=lut[np.rint(rows*255).astype(np.uint8)]
            elif img.is_float:
                rows=rows.clip(0,1)
            tiles=rows.reshape(y1-y0,sy,size,sx,3)
            # Accumulate whole RGB strips with the same per-tile summation order.
            block=result[y0:y1]
            block.fill(0)
            for j in range(sy):
                for i in range(sx):
                    block+=tiles[:,j,:,i]
            block/=sx*sy
        return result
    y,x=(np.arange(size)*n//size for n in (h,w))
    rgb=data.reshape(h,w,4)[y[:,None],x,:3].clip(0,1)
    return linear_rgb(img,rgb)


def linear_rgb(img,rgb):
    # Blender exposes encoded byte pixels here. Float buffers are already
    # scene-linear; data maps must retain their authored channel values.
    if not img.is_float and img.colorspace_settings.name=='sRGB':
        rgb=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    return rgb


def glass_map(material,path,normal=False):
    # Only called for a validated camera_glass graph. Keep authored UVs.
    output=next(n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                and n.is_active_output and n.target in ('ALL','CYCLES'))
    glass=source(source(output.inputs['Surface']).inputs[1])
    ramp=source(glass.inputs['Roughness'])
    if not ramp or ramp.type!='VALTORGB' or ramp.color_ramp.interpolation!='LINEAR':
        return False
    image=source(ramp.inputs[0])
    if not image or image.type!='TEX_IMAGE' or not image.image or image.inputs['Vector'].is_linked:
        return False
    pixels=image_pixels(image)
    x=pixels@np.array([.2126,.7152,.0722],dtype='f')
    lut=np.array([ramp.color_ramp.evaluate(i/4096)[0] for i in range(4097)])
    values=np.interp(x,np.linspace(0,1,len(lut)),lut).clip(0,1)
    packed=np.repeat(values[:,:,None],3,axis=2)
    if normal:
        packed[:,:,1:]=.5
        node=source(glass.inputs['Normal'])
        if node:
            if (node.type!='NORMAL_MAP' or node.space!='TANGENT' or node.uv_map or
                    node.inputs['Strength'].is_linked):
                raise ValueError('expected tangent normal map with active UVs and constant strength')
            tex=source(node.inputs['Color'])
            if not tex or tex.type!='TEX_IMAGE' or tex.inputs['Vector'].is_linked:
                raise ValueError('expected normal image using active UVs')
            vector=2*image_pixels(tex)-1
            strength=float(node.inputs['Strength'].default_value)
            vector*=strength
            vector[:,:,2]+=1-strength
            vector/=np.maximum(np.linalg.norm(vector,axis=2,keepdims=True),1e-8)
            packed[:,:,1:]=.5+.5*vector[:,:,:2]
    with path.open('wb') as f:
        f.write(b'PF\n512 512\n-1.0\n')
        packed.astype('<f4').tofile(f)
    return True


def active_uv(node):
    """Only implicit, direct or identity-mapped active UV coordinates."""
    uv=node.inputs['Vector']
    mapping=source(uv)
    if mapping and mapping.type=='MAPPING':
        if mapping.vector_type not in ('POINT','TEXTURE') or mapping.mute:
            return False
        if any(s.is_linked for s in mapping.inputs[1:]) or [tuple(s.default_value) for s in mapping.inputs[1:]]!=[(0,0,0),(0,0,0),(1,1,1)]:
            return False
        uv=mapping.inputs[0]
        if not uv.is_linked:
            return False  # unconnected Mapping input is a constant, not implicit UV
    if uv.is_linked and (source(uv).type!='TEX_COORD' or uv.links[0].from_socket.name!='UV'):
        return False
    return True


def transmission_image(sock,size):
    """Support active UV image weights, optionally inverted with constant Fac."""
    node=source(sock)
    fac=0.
    if node and node.type=='INVERT' and not node.mute and not node.inputs[0].is_linked:
        fac=node.inputs[0].default_value
        sock=node.inputs[1]
        node=source(sock)
    if not node or node.type!='TEX_IMAGE' or node.mute or not node.image or sock.links[0].from_socket.name!='Color':
        return None
    if not active_uv(node):
        return None
    v=image_pixels(node,size)@np.array([.2126,.7152,.0722],dtype='f')
    return np.clip(v+fac*(1-2*v),0,1)


def studio_map(material,path,size=512,guides=None,tag=None,transmission=False,box=False):
    if size not in (512,1024,2048):
        raise ValueError('unsupported Studio tile size')
    def sample(node):
        return image_pixels(node,size,box)

    nodes=material.node_tree.nodes
    output=next((n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output
                 and n.target in ('ALL','CYCLES')),None)
    surface=source(output.inputs['Surface']) if output else None
    p=surface if surface and surface.type=='BSDF_PRINCIPLED' else next(
        (n for n in nodes if n.type=='BSDF_PRINCIPLED'),None)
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
            x=sample(source(ramp.inputs[0]))@np.array([.2126,.7152,.0722],dtype='f')
            t=np.clip((x-lo.position)/max(1e-6,hi.position-lo.position),0,1)
            f=(lo.color[0]*(1-t)+hi.color[0]*t)[...,None]
            base=sample(source(n.inputs[6]))*(1-f)+np.array(n.inputs[7].default_value[:3])*f
        elif n:
            base=sample(n)
        else:
            return False
    except ValueError:
        return False
    atlas=np.zeros((2*size,2*size,3),dtype='<f4')
    atlas[size:,:size]=base
    emit=next((n for n in nodes if n.type=='EMISSION'),None)
    if emit and source(emit.inputs[0]):
        atlas[size:,size:]=image_pixels(source(emit.inputs[0]),size)*(emit.inputs[1].default_value/4)
        if guides is not None:
            guides.register(tag,atlas[size:,size:])
    for i,key in enumerate(('Roughness','Metallic','Subsurface Weight')):
        sock=p.inputs[key]
        node=source(sock)
        if node and node.type=='TEX_IMAGE':
            value=sample(node)@np.array([.2126,.7152,.0722],dtype='f')
        elif node and node.type=='VALTORGB' and getattr(source(node.inputs[0]),'type',None)=='TEX_IMAGE':
            x=sample(source(node.inputs[0]))@np.array([.2126,.7152,.0722],dtype='f')
            lut=[node.color_ramp.evaluate(j/4096)[0] for j in range(4097)]
            value=np.interp(x,np.linspace(0,1,4097),lut)
        else:
            value=sock.default_value
        atlas[:size,:size,i]=value
    if np.any(atlas[:size,:size,2]>0):
        # Approximate chromatic diffusion in UV space without wrapping chart borders.
        blur=base.copy()
        for step in range(6):
            pad=np.pad(blur,((1,1),(1,1),(0,0)),mode='edge')
            blur=(4*blur+pad[1:-1,2:]+pad[1:-1,:-2]+pad[2:,1:-1]+pad[:-2,1:-1])/8
            for channel,stop in enumerate((5,2,0)):
                if step==stop:
                    atlas[:size,size:,channel]=blur[...,channel]
    elif not p.inputs['IOR'].is_linked and not p.inputs['Specular IOR Level'].is_linked:
        # Reuse the otherwise empty diffusion tile. Zero retains legacy shading.
        eta=max(1.,p.inputs['IOR'].default_value)
        f0=((eta-1)/(eta+1))**2*2*p.inputs['Specular IOR Level'].default_value
        extra=atlas[:size,size:]
        extra[:]=[min(1.,f0),.5,.5]
        # Non-emitting, non-SSS atlas only. Keep normal XY and encode
        # the IOR independently of Specular IOR Level.
        if transmission and not emit and f0<.49 and eta<=3 and p==surface:
            weight=transmission_image(p.inputs['Transmission Weight'],size)
            if weight is not None and weight.max()>0:
                extra[:,:,0]+=128/255
                atlas[size:,size:,0]=weight
                atlas[size:,size:,1]=(eta-1)/2
                atlas[size:,size:,2]=1.
        normal=source(p.inputs['Normal'])
        if (normal and normal.type=='NORMAL_MAP' and normal.space=='TANGENT'
                and not normal.mute and not normal.uv_map and not normal.inputs['Strength'].is_linked):
            tex=source(normal.inputs['Color'])
            if (tex and tex.type=='TEX_IMAGE' and tex.image and not tex.mute
                    and normal.inputs['Color'].links[0].from_socket.name=='Color'
                    and tex.projection=='FLAT' and active_uv(tex)):
                strength=normal.inputs['Strength'].default_value
                vector=(2*sample(tex)-1)*strength
                vector[:,:,2]+=1-strength
                vector/=np.maximum(np.linalg.norm(vector,axis=2,keepdims=True),1e-8)
                extra[:,:,1:]=.5+.5*vector[:,:,:2]
                # Both GPU glassNormal implementations already undo OBJ's
                # reversed V axis. Keep Blender's tangent-space Y unchanged.
    with path.open('wb') as f:
        f.write(f'PF\n{2*size} {2*size}\n-1.0\n'.encode())
        atlas.clip(0,1).tofile(f)
    return True
