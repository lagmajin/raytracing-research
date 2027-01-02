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


def blackbody_rgb(temperature):
    """Approximate scene-linear blackbody with the repository's spectral model."""
    import sys
    from pathlib import Path
    tools = str(Path(__file__).resolve().parents[2]/'tools')
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from emission_lights import LAM, planck_nm, cmf, RGB_FROM_XYZ
    spectrum = planck_nm(LAM, temperature)
    xyz = np.asarray(cmf(LAM)) @ spectrum
    return Vector(np.maximum(0, RGB_FROM_XYZ @ (xyz/xyz[1])))


def emission_power(emission):
    if not emission or emission.type!='EMISSION' or emission.mute:
        raise ValueError('expected active Emission')
    color = emission.inputs['Color']
    if color.is_linked:
        bb = source(color)
        if bb.type!='BLACKBODY' or bb.mute or bb.inputs[0].is_linked or bb.inputs[0].default_value<800:
            raise ValueError('expected constant blackbody temperature >= 800 K')
        rgb = blackbody_rgb(bb.inputs[0].default_value)
    else:
        rgb = Vector(color.default_value[:3])
    strength = emission.inputs['Strength']
    smooth = 0.0
    if strength.is_linked:
        fall = source(strength)
        if (fall.type!='LIGHT_FALLOFF' or fall.mute or strength.links[0].from_socket.name!='Quadratic'
                or any(s.is_linked for s in fall.inputs)):
            raise ValueError('expected constant quadratic falloff')
        smooth = fall.inputs['Smooth'].default_value
        strength = fall.inputs['Strength']
    return rgb*strength.default_value, smooth


def lamp_power(lamp):
    rgb = Vector(lamp.color)*lamp.energy
    if not lamp.use_nodes:
        return rgb, 0.0
    out = next((n for n in lamp.node_tree.nodes if n.type=='OUTPUT_LIGHT'
                and n.is_active_output and n.target in ('ALL','CYCLES')), None)
    power,smooth=emission_power(source(out.inputs['Surface']) if out else None)
    if smooth and lamp.type=='SUN':
        raise ValueError('smooth falloff requires a finite emitter')
    return rgb*power,smooth


def surface_emitters(materials, dest, probes=None):
    """Collect hit-only emitters before evaluating the geometry depsgraph."""
    from blender_sky import portal_map
    result={}
    for mat in materials:
        if not mat.use_nodes:
            continue
        out=next((n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                  and n.is_active_output and n.target in ('ALL','CYCLES')),None)
        root=source(out.inputs['Surface']) if out else None
        if not root or root.mute:
            continue
        path=None
        if root.type=='EMISSION' and not root.inputs['Strength'].is_linked:
            try:
                rgb,_=emission_power(root)
            except ValueError:
                continue
            tag='emitStudio'+str(len(result))
        elif root.type=='MIX_SHADER':
            gate,front,emitter=map(source,root.inputs)
            if not (gate and gate.type=='NEW_GEOMETRY' and not gate.mute
                    and root.inputs[0].links[0].from_socket.name=='Backfacing'
                    and front and front.type=='BSDF_TRANSPARENT' and not front.mute
                    and not front.inputs['Color'].is_linked
                    and all(c==1.0 for c in front.inputs['Color'].default_value[:3])
                    and emitter and emitter.type=='EMISSION' and not emitter.mute
                    and not emitter.inputs['Strength'].is_linked):
                continue
            hsv=source(emitter.inputs['Color'])
            if not hsv or hsv.type!='HUE_SAT' or hsv.mute:
                continue
            curve=source(hsv.inputs['Color'])
            if not curve or curve.type!='CURVE_RGB' or curve.mute:
                continue
            sky=source(curve.inputs['Color'])
            if not sky or sky.type!='TEX_SKY' or sky.mute or sky.sky_type!='HOSEK_WILKIE':
                continue
            coord=source(sky.inputs[0])
            if not (coord and coord.type=='TEX_COORD' and not coord.mute
                    and sky.inputs[0].links[0].from_socket.name=='Reflection'):
                continue
            if (curve.inputs['Fac'].is_linked or
                    any(hsv.inputs[k].is_linked for k in ('Hue','Saturation','Value','Fac'))):
                continue
            tag='skyStudio'+str(len(result))
            path=dest.with_name(dest.stem+'-'+tag+'.pfm')
            portal_map(mat,path,emitter)
            with path.open('rb') as f:
                header=b''.join(f.readline() for _ in range(3))
                values=np.fromfile(f,dtype='<f4').reshape(-1,3)
            if probes is not None:
                probes[path]=values.reshape(256,512,3)
            rgb=np.maximum(values.max(axis=0),1e-6)
            with path.open('wb') as f:
                f.write(header)
                (values/rgb).clip(0,1).tofile(f)
        else:
            continue
        shader=dest.with_name(dest.stem+'-'+tag+'.mtlx')
        color=','.join(format(x,'.9g') for x in rgb)
        shader.write_text(f'<materialx version="1.38"><constant name="radiance" type="color3">'
                          f'<input name="value" type="color3" value="{color}"/></constant></materialx>')
        result[mat.as_pointer()]=(tag,shader,path)
    return result


def studio_lights(scene, camera, graph, path, analytic=False, clamp=None, auto_clamp=False):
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
        if not analytic and (lamp.type not in ('AREA','POINT') or lamp.use_nodes):
            continue
        if lamp.type not in ('AREA','POINT','SUN'):
            print('Unsupported Studio lamp',obj.name,lamp.type)
            continue
        try:
            power,smooth = lamp_power(lamp)
        except ValueError as error:
            print('Unsupported Studio lamp',obj.name,error)
            continue
        if max(power)<=0:
            continue
        p=inst.matrix_world.translation
        u=v=Vector((0,0,0))
        point=lamp.type=='POINT'
        flag=4 if analytic and not lamp.use_shadow else 0
        if lamp.type=='SUN':
            toward=inst.matrix_world.to_3x3().col[2].normalized()
            if toward.length_squared==0:
                raise ValueError('degenerate sun transform')
            lights.append([*toward,2+flag,*u,0,*v,0,*power,math.sin(.5*min(math.pi,lamp.angle))])
            continue
        scale=4*math.pi
        if point and smooth:
            u=Vector((smooth,0,0))
        if not point:
            mat=inst.matrix_world.to_3x3()
            u=mat@Vector((lamp.size,0,0))
            v=mat@Vector((0,-(lamp.size_y if lamp.shape in ('RECTANGLE','ELLIPSE') else lamp.size),0))
            scale=math.pi*u.cross(v).length
        if scale>0:
            flux=power/scale if analytic else Vector(lamp.color)*(lamp.energy/scale)
            lights.append([*p,int(point)+flag,*u,0,*v,0,*flux,lamp.shadow_soft_size if point else -smooth if smooth else 0])
    if clamp or (clamp is None and auto_clamp and len(lights)>=2):
        if len(lights)<2:
            raise ValueError('Studio sample limits require at least two analytic lights')
        direct=3*scene.cycles.sample_clamp_direct
        indirect=3*scene.cycles.sample_clamp_indirect
        if direct==1705:
            raise ValueError('sample limit conflicts with guide marker')
        lights[1][7]=-direct
        lights[1][11]=-indirect
    print('studio sources',len(lights),'points',sum(l[3]%4==1 for l in lights),
          'suns',sum(l[3]%4==2 for l in lights),'radius',radius,'focus',focus)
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


def image_displacement(material, image):
    """Recognize a linear height signal driven by the same UV image."""
    for out in material.node_tree.nodes:
        if out.type!='OUTPUT_MATERIAL' or not out.is_active_output or out.target not in ('ALL','CYCLES'):
            continue
        disp=source(out.inputs['Displacement'])
        if not disp or disp.type!='DISPLACEMENT' or disp.mute or disp.inputs['Scale'].is_linked:
            continue
        mul=source(disp.inputs['Height'])
        if (not mul or mul.type!='MATH' or mul.mute or mul.operation!='MULTIPLY'
                or mul.inputs[1].is_linked or mul.use_clamp):
            continue
        tex=source(mul.inputs[0])
        if (tex and tex.type=='TEX_IMAGE' and not tex.mute and tex.image==image
                and not tex.inputs['Vector'].is_linked and tex.projection=='FLAT'
                and tex.extension=='REPEAT' and mul.inputs[0].links[0].from_socket.name=='Color'):
            return (1.,mul.inputs[1].default_value*disp.inputs['Scale'].default_value)
    return None


def weighted_diffuse(material, mesh):
    """Constant Mix with an empty closure absorbs that branch's energy."""
    if not material.node_tree:
        return None
    out=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
              and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    mix=source(out.inputs['Surface']) if out else None
    if not mix or mix.type!='MIX_SHADER' or mix.mute or mix.inputs[0].is_linked:
        return None
    a,b=mix.inputs[1:3]
    if a.is_linked==b.is_linked:
        return None
    bsdf=source(a if a.is_linked else b)
    if (not bsdf or bsdf.type!='BSDF_DIFFUSE' or bsdf.mute or bsdf.inputs['Normal'].is_linked
            or bsdf.inputs['Roughness'].is_linked or bsdf.inputs['Roughness'].default_value!=0):
        return None
    f=mix.inputs[0].default_value
    weight=1-f if a.is_linked else f
    socket=bsdf.inputs['Color']
    tex=source(socket)
    overlay=0.0
    if tex and tex.type=='MIX' and not tex.mute and tex.data_type=='RGBA' and tex.blend_type=='OVERLAY':
        # Missing geometry attributes evaluate to black, including after positive gamma.
        other=source(tex.inputs[7])
        if other and other.type=='GAMMA' and not other.mute:
            if other.inputs['Gamma'].is_linked or other.inputs['Gamma'].default_value<=0:
                return None
            other=source(other.inputs['Color'])
        if (not other or other.type!='ATTRIBUTE' or other.mute or other.attribute_type!='GEOMETRY'
                or not other.attribute_name or other.attribute_name in mesh.attributes
                or tex.inputs[0].is_linked):
            return None
        overlay=tex.inputs[0].default_value
        socket=tex.inputs[6]
        tex=source(socket)
    if (not tex or tex.type!='TEX_IMAGE' or tex.mute or not tex.image or
            socket.links[0].from_socket.name!='Color' or tex.inputs['Vector'].is_linked or tex.projection!='FLAT' or tex.extension!='REPEAT'):
        return None
    return tex.image,weight,overlay


def diffuse_gloss_mix(surface, path, size, box):
    """Image diffuse plus a constant neutral isotropic glossy closure."""
    if surface.mute or surface.inputs[0].is_linked:
        return False
    a,b=map(source,surface.inputs[1:3])
    if not a or not b or a.mute or b.mute:
        return False
    f=surface.inputs[0].default_value
    if b.type=='BSDF_DIFFUSE':
        a,b,f=b,a,1-f
    if a.type!='BSDF_DIFFUSE' or b.type!='BSDF_GLOSSY' or not 0<f<1:
        return False
    if any(b.inputs[k].is_linked for k in ('Color','Roughness','Anisotropy')):
        return False
    rgb=b.inputs['Color'].default_value[:3]
    tex=source(a.inputs['Color'])
    if (max(rgb)-min(rgb)>1e-6 or b.inputs['Anisotropy'].default_value!=0
            or not tex or tex.type!='TEX_IMAGE' or tex.mute or not tex.image
            or tex.inputs['Vector'].is_linked or tex.extension!='REPEAT'
            or tex.projection!='FLAT' or a.inputs['Roughness'].is_linked
            or a.inputs['Roughness'].default_value!=0):
        return False
    # Preserve fine strokes on high-resolution diffuse artwork.
    if max(tex.image.size)>2*size:
        size=max(size,min(1024,max(tex.image.size)))
    atlas=np.zeros((2*size,2*size,3),dtype='<f4')
    atlas[size:,:size]=image_pixels(tex,size,box)
    atlas[:size,:size]=[b.inputs['Roughness'].default_value,f,0]
    # Reserve a GB pair outside the tangent normal disk, distinct
    # from the all-zero sentinel. Blue carries the neutral gloss.
    atlas[:size,size:]=[1,0,(.675 if b.distribution=='MULTI_GGX' else .025)+.30*rgb[0]]
    with path.open('wb') as fp:
        fp.write(f'PF\n{2*size} {2*size}\n-1.0\n'.encode())
        atlas.clip(0,1).tofile(fp)
    return True


def glossy_uv_scale(mesh,slot,verts):
    """Quantize world length per UV unit to share maps across instances."""
    world=uv_area=0.
    uv=mesh.uv_layers.active.data
    for tri in mesh.loop_triangles:
        if tri.material_index!=slot:
            continue
        a,b,c=(uv[i].uv for i in tri.loops)
        u,v=b-a,c-a
        area=abs(u.x*v.y-u.y*v.x)
        if area>1e-10:
            p,q,r=(verts[i] for i in tri.vertices)
            world+=(q-p).cross(r-p).length
            uv_area+=area
    if not world or not uv_area:
        return None
    return 2.**(round(2*np.log2(world/uv_area))/4)


def filtered_uv(node,size,box):
    """Sample nonintegral repeat textures at texel centers in linear RGB."""
    w,h=node.image.size
    if not box or not w or not h or (w%size==0 and h%size==0) or node.interpolation!='Linear':
        return image_pixels(node,size,box)
    data=np.empty(w*h*4,dtype='f')
    node.image.pixels.foreach_get(data)
    image=data.reshape(h,w,4)
    def axis(n):
        x=(np.arange(size)+.5)*n/size-.5
        i=np.floor(x).astype(int)
        return i%n,(i+1)%n,(x-i).astype('f')
    a,b,u=axis(w)
    c,d,v=axis(h)
    def row(y):
        def tap(x):
            return linear_rgb(node.image,image[y[:,None],x,:3].clip(0,1))
        return tap(a)*(1-u[:,None])+tap(b)*u[:,None]
    return row(c)*(1-v[:,None,None])+row(d)*v[:,None,None]


def uv_graph(size,box,paint,detail=False,missing_black=False):
    cache={}
    def rgb(sock):
        node=source(sock)
        if not node or node.mute:
            raise ValueError
        if node.type in ('TEX_IMAGE','VALTORGB') and sock.links[0].from_socket.name!='Color':
            raise ValueError
        if node in cache:
            return cache[node]
        if node.type=='TEX_IMAGE' and active_uv(node) and node.projection=='FLAT' and node.extension=='REPEAT':
            value=(filtered_uv if detail else image_pixels)(node,size,box)
        elif paint and node.type=='ATTRIBUTE' and node.attribute_type=='GEOMETRY' and sock.links[0].from_socket.name=='Color':
            mesh,slot,verts,transform=paint
            if (missing_black and node.attribute_name and node.attribute_name not in mesh.attributes
                    and not node.attribute_name.startswith(('geom:', 'object:'))):
                # Absent named geometry color is black. Keep evaluating downstream
                # ramps and Overlay instead of dropping the complete UV graph.
                value=np.zeros((size,size,3),dtype='f')
                cache[node]=value
                return value
            if node.attribute_name not in mesh.color_attributes:
                raise ValueError
            # Overlay on middle grey returns the interpolated linear attribute.
            grey=np.full((size,size,3),.5,dtype='f')
            value=bake_detail(grey,None,mesh,slot,verts,transform,(node.attribute_name,1),None)
        elif paint and node.type=='BRIGHTCONTRAST' and not any(x.is_linked for x in node.inputs[1:]):
            c=node.inputs['Contrast'].default_value
            value=np.maximum(0,(1+c)*rgb(node.inputs['Color'])+node.inputs['Bright'].default_value-.5*c)
        elif node.type=='CURVE_RGB' and not node.inputs['Fac'].is_linked:
            value=apply_rgb_curve(node,rgb(node.inputs['Color']))
        elif node.type=='MIX' and node.data_type=='RGBA' and node.blend_type in (('MIX','MULTIPLY','OVERLAY') if paint else ('MIX','MULTIPLY')) and not node.inputs[0].is_linked:
            a,b=rgb(node.inputs[6]),rgb(node.inputs[7])
            f=node.inputs[0].default_value
            if node.clamp_factor:
                f=np.clip(f,0,1)
            if node.blend_type=='OVERLAY':
                b=np.where(a<.5,2*a*b,1-2*(1-a)*(1-b))
            value=a+f*((a*b if node.blend_type=='MULTIPLY' else b)-a)
        elif node.type=='VALTORGB' and node.color_ramp.interpolation=='LINEAR' and len(node.color_ramp.elements)==2:
            a,b=node.color_ramp.elements
            t=np.clip((scalar(node.inputs[0])-a.position)/max(1e-8,b.position-a.position),0,1)
            value=np.array(a.color[:3])+t[...,None]*(np.array(b.color[:3])-a.color[:3])
        else:
            raise ValueError
        if node.type=='MIX' and node.clamp_result:
            value=value.clip(0,1)
        cache[node]=value
        return value

    def scalar(sock):
        if not sock.is_linked:
            return sock.default_value
        node=source(sock)
        if node and node.type=='MATH' and not node.mute and node.operation=='POWER' and not node.inputs[1].is_linked and node.inputs[1].default_value>0:
            return np.maximum(0,scalar(node.inputs[0]))**node.inputs[1].default_value
        return rgb(sock)@np.array([.2126,.7152,.0722],dtype='f')

    return rgb,scalar


def layered_color(material,path,mesh,slot,verts,linear,beckmann,size=512,box=True,enhanced=False,filter_color=False,ggx_bump=False):
    """Flatten static UV graphs only. Leave unsupported closures to the old importer."""
    from mathutils import Matrix
    out=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
              and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    root=source(out.inputs['Surface']) if out else None
    if not root or root.mute:
        return False
    paint=(mesh,slot,verts,Matrix.Identity(3))
    if root.type=='BSDF_GLOSSY':
        return glossy_image_map(root,path,size,box,(*paint,linear),beckmann,paint,enhanced)
    if root.type!='MIX_SHADER' or root.inputs[0].is_linked:
        return False
    a,b=map(source,root.inputs[1:3])
    if not a or not b or a.mute or b.mute or a.type!='BSDF_DIFFUSE' or b.type!='BSDF_GLOSSY':
        return False
    f=root.inputs[0].default_value
    if not 0<f<1 or any(x.is_linked or x.default_value!=0 for x in (a.inputs['Roughness'],b.inputs['Anisotropy'])):
        return False
    rgb,scalar=uv_graph(size,box,paint,enhanced,missing_black=enhanced)
    try:
        base=rgb(a.inputs['Color'])
        socket=b.inputs['Color']
        tint=rgb(socket) if socket.is_linked else np.asarray(socket.default_value[:3])
        if np.max(np.ptp(tint,axis=-1))>1e-5:
            return False
        rough=scalar(b.inputs['Roughness'])
        detail=None
        bump=source(a.inputs['Normal'])
        if enhanced and bump and bump==source(b.inputs['Normal']) and bump.type=='BUMP' and not bump.mute:
            if not any(bump.inputs[k].is_linked for k in ('Strength','Distance','Normal')):
                height=rgb(bump.inputs['Height'])
                detail=(bump.inputs['Strength'].default_value,
                        bump.inputs['Distance'].default_value*(-1 if bump.invert else 1))
        elif enhanced and not bump and not b.inputs['Normal'].is_linked:
            tex=source(a.inputs['Color'])
            if tex and tex.type=='MIX':
                tex=source(tex.inputs[6])
            if tex and tex.type=='TEX_IMAGE':
                detail=image_displacement(material,tex.image)
                if detail:
                    height=filtered_uv(tex,size,box)
                    # Binomial height footprint before differentiating. A raw
                    # one-texel derivative aliases when a pixel spans many texels.
                    if box:
                        for axis in (0,1):
                            for step in (1,2):
                                if filter_color:
                                    base=(2*base+np.roll(base,step,axis)+np.roll(base,-step,axis))*.25
                                height=(2*height+np.roll(height,step,axis)+np.roll(height,-step,axis))*.25
    except ValueError:
        return False
    atlas=np.zeros((2*size,2*size,3),dtype='<f4')
    atlas[size:,:size]=base
    atlas[:size,:size,0]=rough
    atlas[:size,:size,1]=f
    atlas[:size,size:,0]=1
    atlas[:size,size:,2]=(.675 if b.distribution=='MULTI_GGX' else .025)+.30*tint[...,0].clip(0,1)
    if detail and (b.distribution=='BECKMANN' or (ggx_bump and b.distribution=='GGX')):
        # Non-emitting closure pair. Reserve an out-of-disk marker and
        # store the shared tangent normal plus reflectance in the spare tile.
        slopes=bake_detail(base,height,*paint,None,detail,linear if ggx_bump else None)
        atlas[:size,size:]=[1,0,.45 if b.distribution=='BECKMANN' else .55]
        atlas[size:,size:,:2]=slopes[:size,size:,1:]
        atlas[size:,size:,2]=tint[...,0].clip(0,1)
    with path.open('wb') as fp:
        fp.write(f'PF\n{2*size} {2*size}\n-1.0\n'.encode())
        atlas.clip(0,1).tofile(fp)
    return True


def glossy_image_map(surface,path,size,box,geometry,beckmann=False,paint=None,enhanced=False):
    """Bake UV-driven isotropic Glossy into the Studio metal atlas."""
    if surface.mute or not surface.inputs['Color'].is_linked:
        return False
    aniso=surface.inputs.get('Anisotropy')
    if aniso and (aniso.is_linked or aniso.default_value!=0):
        return False
    rgb,scalar=uv_graph(size,box,paint,enhanced)
    try:
        color=rgb(surface.inputs['Color'])
        rough=scalar(surface.inputs['Roughness'])
        bump=source(surface.inputs['Normal'])
        if bump and geometry:
            if (bump.mute or bump.type!='BUMP' or bump.inputs['Normal'].is_linked
                    or any(bump.inputs[k].is_linked for k in ('Distance','Strength'))):
                return False
            height=rgb(bump.inputs['Height'])
            params=(bump.inputs['Strength'].default_value,bump.inputs['Distance'].default_value*(-1 if bump.invert else 1))
            if isinstance(geometry,float):
                atlas=np.zeros((2*size,2*size,3),dtype='<f4')
                atlas[size:,:size]=color
                z=height@np.array([.2126,.7152,.0722],dtype='f')
                scale=.5*size*params[1]/geometry
                grad=np.stack([(np.roll(z,-1,k)-np.roll(z,1,k))*scale for k in (1,0)],axis=-1)
                # Blend the perturbed unit normal with the base normal.
                f=np.clip(params[0],0,1)
                xy=-f*grad
                nz=(1-f)*np.sqrt(1+(grad*grad).sum(axis=-1))+f
                atlas[:size,size:,1:]=.5+.5*xy/np.sqrt(nz*nz+(xy*xy).sum(axis=-1))[...,None]
            else:
                atlas=bake_detail(color,height,*geometry[:4],None,params,*geometry[4:])
        else:
            atlas=np.zeros((2*size,2*size,3),dtype='<f4')
            atlas[size:,:size]=color
    except ValueError:
        return False
    atlas[:size,:size,0]=rough
    atlas[:size,:size,1]=1
    if beckmann and surface.distribution=='BECKMANN':
        atlas[:size,size:,0]=.75
        if enhanced and paint and bump and geometry:
            # Small slopes disappear in UNORM8. Store signed offsets about
            # code 128 with a single scale for the entire filtered tile.
            tile=atlas[:size,size:]
            xy=tile[:,:,1:]*2-1
            if np.max(np.abs(xy))<=1/64:
                tile[:,:,0]=.625
                tile[:,:,1:]=(128+8128*xy)/255
    with path.open('wb') as fp:
        fp.write(f'PF\n{2*size} {2*size}\n-1.0\n'.encode())
        atlas.clip(0,1).astype('<f4').tofile(fp)
    return True


def studio_map(material,path,size=512,guides=None,tag=None,transmission=False,box=False,geometry=None,beckmann=False):
    if size not in (512,1024,2048):
        raise ValueError('unsupported Studio tile size')
    def sample(node):
        return image_pixels(node,size,box)

    nodes=material.node_tree.nodes
    output=next((n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output
                 and n.target in ('ALL','CYCLES')),None)
    surface=source(output.inputs['Surface']) if output else None
    if surface and surface.type=='BSDF_GLOSSY':
        return glossy_image_map(surface,path,size,box,geometry,beckmann)
    if surface and surface.type=='MIX_SHADER' and diffuse_gloss_mix(surface,path,size,box):
        return True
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


def diffuse_curve(material, random_value):
    """Resolve constant-per-instance selection of a UV image and RGB curves."""
    from mathutils import Matrix, Euler
    output=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                 and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    shader=source(output.inputs['Surface']) if output else None
    if not shader or shader.mute or shader.type!='BSDF_DIFFUSE':
        return None
    node=source(shader.inputs['Color'])
    paint=None
    for _ in range(6):
        if not node or node.mute:
            return None
        if node.type!='MIX' or node.data_type!='RGBA':
            break
        factor=source(node.inputs[0])
        overlay=source(node.inputs[7])
        if node.blend_type=='OVERLAY' and overlay and overlay.type=='ATTRIBUTE':
            if not node.inputs[0].is_linked and not overlay.mute and overlay.attribute_type=='GEOMETRY':
                paint=(overlay.attribute_name,node.inputs[0].default_value)
            node=source(node.inputs[6])
            continue
        if node.blend_type!='MIX' or not factor or factor.type!='MATH' or factor.mute:
            return None
        if factor.operation not in ('GREATER_THAN','LESS_THAN') or factor.inputs[1].is_linked:
            return None
        obj=source(factor.inputs[0])
        if not obj or obj.type!='OBJECT_INFO' or factor.inputs[0].links[0].from_socket.name!='Random':
            return None
        threshold=factor.inputs[1].default_value
        second=random_value>threshold if factor.operation=='GREATER_THAN' else random_value<threshold
        node=source(node.inputs[7 if second else 6])
    if not node or node.type!='CURVE_RGB' or node.mute or node.inputs['Fac'].is_linked:
        return None
    tex=source(node.inputs['Color'])
    if not tex or tex.type!='TEX_IMAGE' or tex.mute or not tex.image or tex.extension!='REPEAT':
        return None
    mapping=source(tex.inputs[0])
    if not mapping or mapping.type!='MAPPING' or mapping.mute or mapping.vector_type not in ('POINT','TEXTURE'):
        return None
    coord=source(mapping.inputs[0])
    if not coord or coord.type!='TEX_COORD' or mapping.inputs[0].links[0].from_socket.name!='UV':
        return None
    if any(x.is_linked for x in mapping.inputs[1:4]):
        return None
    loc,rot,scale=(x.default_value for x in mapping.inputs[1:4])
    transform=Matrix.LocRotScale(Vector(loc),Euler(rot),Vector(scale))
    if mapping.vector_type=='TEXTURE':
        if not all(scale):
            return None
        transform.invert()
    bump=source(shader.inputs['Normal'])
    height=None
    if (bump and bump.type=='BUMP' and not bump.mute and
            source(bump.inputs['Height'])==tex and
            bump.inputs['Height'].links[0].from_socket.name=='Color' and
            not any(bump.inputs[k].is_linked for k in ('Strength','Distance','Normal'))):
        height=(bump.inputs['Strength'].default_value,
                bump.inputs['Distance'].default_value*(-1 if bump.invert else 1))
    return node,tex.image,transform,paint,height


def apply_rgb_curve(node,rgb):
    mapping=node.mapping
    mapping.initialize()
    grid=np.linspace(0,1,1025)
    tables=[[mapping.evaluate(c,float(x)) for x in grid] for c in mapping.curves]
    factor=node.inputs['Fac'].default_value
    result=rgb.copy()
    for k in range(3):
        value=np.interp(rgb[:,:,k],grid,tables[3])
        target=np.interp(value,grid,tables[k])
        result[:,:,k]+=factor*(target-rgb[:,:,k])
    return result.clip(0,1)


def sky_split(rgb, thin, side):
    """Positive tangent hemisphere mass in the renderer's reflected sky lookup."""
    h,w=rgb.shape[:2]
    theta=(np.arange(h)+.5)[:,None]*(np.pi/h)
    phi=((np.arange(w)+.5)/w-.5)*(2*np.pi)
    # Input is the bottom-up Blender film. Reflecting about the axis-aligned
    # portal changes only the normal coordinate, leaving the tangent unchanged.
    positive=(np.sin(phi)>0, np.cos(phi)>0, np.cos(theta)<0)[thin]
    # Back hits reflect toward the hemisphere opposite the geometric normal.
    normal=(np.sin(theta)*np.cos(phi), -np.cos(theta), np.sin(theta)*np.sin(phi))[thin]
    weight=np.maximum(rgb @ [.2126,.7152,.0722],0)*np.sin(theta)*np.maximum(-side*normal,0)
    total=weight.sum()
    if not np.isfinite(total) or total<=0:
        return .5
    return float(np.clip((weight*positive).sum()/total,.125,.875))


def portal_weights(rgb, thin, side):
    """Integrate the reflected probe over four rectified angular cells."""
    h,w=rgb.shape[:2]
    theta=(np.arange(h)+.5)[:,None]*(np.pi/h)
    phi=((np.arange(w)+.5)/w-.5)*(2*np.pi)
    xyz=np.broadcast_arrays(np.sin(theta)*np.cos(phi),-np.cos(theta),np.sin(theta)*np.sin(phi))
    z=-side*xyz[thin]
    u,v=xyz[(thin+2)%3],xyz[(thin+1)%3]
    valid=(np.abs(u)<2*z)&(np.abs(v)<2*z)
    mass=np.maximum(rgb@[.2126,.7152,.0722],0)*np.sin(theta)
    cells=np.bincount((u[valid]>=0).astype(int)+2*(v[valid]>=0),weights=mass[valid],minlength=4)
    if not np.all(np.isfinite(cells)) or max(cells)<=0:
        return .5
    # One spare float lane. Four positive 5-bit weights and a format marker.
    return -(2**20+sum(max(1,round(float(x)*31))<<(5*i) for i,x in enumerate(cells/max(cells))))


def pack_window(path, windows, diffuse_limit=None, *, flat_lamps=False, masked=False, local_panel=False):
    """Pack the largest thin sky opening into unused W lanes of lights 3–6."""
    lines=path.read_text().splitlines()
    if len(lines)<7 or not windows:
        return False
    best=None
    for lo,hi,probe,normal in windows:
        half=(hi-lo)*.5
        thin=min(range(3),key=lambda i:half[i])
        if half[thin]>max(half)*1e-5:
            continue
        half[thin]=0
        area=4*half[(thin+1)%3]*half[(thin+2)%3]
        if area>1e-8 and (best is None or area>best[0]):
            best=(area,(lo+hi)*.5,half,probe,thin,normal[thin])
    if not best:
        return False
    # Reserve a fraction of the proposals for the strongest area emitter.
    # Power is proportional to luminance times area. Never change the flux.
    dominant=near=0
    peak=near_power=0.0
    for index,row in enumerate(lines[1:],1):
        lamp=list(map(float,row.split()))
        if lamp[3] not in (0,4):
            continue
        area=Vector(lamp[4:7]).cross(Vector(lamp[8:11])).length
        power=area*sum(x*y for x,y in zip(lamp[12:15],(.2126,.7152,.0722)))
        if power>peak:
            peak,dominant=power,index
        if local_panel and lamp[3]==0 and index<=255 and power>near_power:
            near_power,near=power,index
    # Preserve the integer dominant index. The fraction is an exact binary
    # encoding of an optional shadow-casting area light, not a radiance gain.
    metadata=[-1831,*best[1],*best[2],dominant+near/256]
    if len(lines)>=8:
        suns=[(sum(float(v) for v in row.split()[12:15]),index)
              for index,row in enumerate(lines[1:],1) if float(row.split()[3]) in (2,6)]
        metadata.append(max(suns,default=(0,0))[1])
        # Spare V.w of light seven. Zero remains the legacy uniform guide.
        if best[3] is not None and float(lines[7].split()[11])==0:
            metadata.append((portal_weights if masked else sky_split)(best[3],best[4],np.sign(best[5])))
    if diffuse_limit is not None and len(lines)>8:
        fields=lines[8].split()
        if float(fields[7])==0 and float(fields[11])==0:
            fields[7],fields[11]='-1832',str(int(diffuse_limit))
            lines[8]=' '.join(fields)
    # Explicit lamp class versus mesh emission with Cycles light tree off.
    # Leave older files, small tables and occupied lanes alone.
    if flat_lamps and best[3] is not None and len(lines)>9:
        fields=lines[9].split()
        if float(fields[7])==0 and float(fields[11])==0:
            fields[7],fields[11]='-1833','0.5'
            lines[9]=' '.join(fields)
    for j,value in enumerate(metadata):
        idx=3+j//2
        fields=lines[idx].split()
        col=7+4*(j%2)
        if float(fields[col])!=0:
            return False
        fields[col]=format(value,'.9g')
        lines[idx]=' '.join(fields)
    path.write_text('\n'.join(lines)+'\n')
    return True


def tangent_slopes(n,t,U,V,dx,dy):
    """Solve grad(h).(U,V)=(dx,dy) then encode in the GPU's projected U frame."""
    def unit(a):
        return a/np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-20)
    n=unit(n)
    t=unit(t-n*np.sum(n*t,axis=1,keepdims=True))
    b=np.cross(n,t)
    u0,u1=t@U,b@U
    v0,v1=t@V,b@V
    det=u0*v1-u1*v0
    inv=np.divide(1.,det,out=np.zeros_like(det),
                  where=np.abs(det)>1e-7*np.linalg.norm(U)*np.linalg.norm(V))
    a=(dx*v1-dy*u1)*inv
    c=(dy*u0-dx*v0)*inv
    length=np.maximum(np.hypot(u0,u1),1e-20)
    return (a*u0+c*u1)/length, np.sign(det)*(c*u0-a*u1)/length


def bake_detail(rgb, raw, mesh, slot, vertices, transform, paint, height, linear=None):
    # Rasterize loop colors in the same transformed UV space as the sampled
    # color map. Wrapped or overlapping islands share texels; last face wins.
    h,w=rgb.shape[:2]
    uv=mesh.uv_layers.active.data
    attr=mesh.color_attributes.get(paint[0]) if paint else None
    if attr and attr.domain not in ('POINT','CORNER'):
        attr=None
    if not attr and not height:
        return rgb
    result=rgb.copy()
    if linear is not None:
        try:
            mesh.calc_tangents(uvmap=mesh.uv_layers.active.name)
            normal_matrix=linear.inverted_safe().transposed()
        except RuntimeError:
            linear=None  # Unsupported topology, use face derivatives.
    if height:
        slope=raw@np.array([.2126,.7152,.0722],dtype='f')
        dx=(np.roll(slope,-1,1)-np.roll(slope,1,1))*(.5*w*height[1])
        dy=(np.roll(slope,-1,0)-np.roll(slope,1,0))*(.5*h*height[1])
        atlas=np.zeros((h*2,w*2,3),dtype='<f4')
        atlas[:h,w:,1:]=.5
        atlas[:h,:w,0]=1
    for tri in mesh.loop_triangles:
        if tri.material_index!=slot:
            continue
        points=[transform@Vector((*uv[i].uv,0)) for i in tri.loops]
        xy=np.array([(t.x*w-.5,t.y*h-.5) for t in points])
        a,b,c=xy
        u,v=b-a,c-a
        det=u[0]*v[1]-u[1]*v[0]
        if abs(det)<1e-9 or not np.isfinite(xy).all():
            continue
        x0,y0=np.ceil(xy.min(0)).astype(int)
        x1,y1=np.floor(xy.max(0)).astype(int)
        if x1<x0 or y1<y0 or (x1-x0+1)*(y1-y0+1)>4*w*h:
            continue
        row,col=np.ogrid[y0:y1+1,x0:x1+1]
        du=((col-a[0])*v[1]-(row-a[1])*v[0])/det
        dv=((row-a[1])*u[0]-(col-a[0])*u[1])/det
        inside=(du>=0)&(dv>=0)&(du+dv<=1)
        j,i=np.nonzero(inside)
        if not len(i):
            continue
        x,y=(i+x0)%w,(j+y0)%h
        if attr:
            ids=tri.loops if attr.domain=='CORNER' else tri.vertices
            ca,cb,cc=np.array([attr.data[k].color[:3] for k in ids])
            ink=ca+du[j,i,None]*(cb-ca)+dv[j,i,None]*(cc-ca)
            base=rgb[y,x]
            overlay=np.where(base<.5,2*base*ink,1-2*(1-base)*(1-ink))
            result[y,x]=base+paint[1]*(overlay-base)
        if height:
            # Express the physical surface derivatives in the tangent frame.
            p,q,r=(vertices[k] for k in tri.vertices)
            U=((q-p)*v[1]-(r-p)*u[1])*(w/det)
            V=((r-p)*u[0]-(q-p)*v[0])*(h/det)
            if U.length<1e-8:
                continue
            skew=U.normalized().dot(V)
            span=(V-U.normalized()*skew).length
            if span<1e-8:
                continue
            sx=dx[y,x]/U.length
            sy=(dy[y,x]-skew*sx)/span
            if linear is not None and (tri.use_smooth or mesh.has_custom_normals):
                weights=np.column_stack((1-du[j,i]-dv[j,i],du[j,i],dv[j,i]))
                normals=np.array([(normal_matrix@mesh.corner_normals[k].vector).normalized() for k in tri.loops])
                tangents=np.array([(linear@mesh.loops[k].tangent).normalized() for k in tri.loops])
                if np.all(np.linalg.norm(tangents,axis=1)>.5):
                    sx,sy=tangent_slopes(weights@normals,weights@tangents,
                                         np.asarray(U),np.asarray(V),dx[y,x],dy[y,x])
            nz=1/np.sqrt(1+sx*sx+sy*sy)
            strength=min(1,max(0,height[0]))
            z=1-strength+strength*nz
            t=-strength*nz/np.sqrt(z*z+(strength*nz)**2*(sx*sx+sy*sy))
            atlas[y,x+w,1]=.5+.5*t*sx
            atlas[y,x+w,2]=.5+.5*t*sy
    if height:
        atlas[h:,:w]=result
        return atlas
    return result


def dielectric_map(material, path, size=512):
    """Standalone glass with optional UV bump, in the native roughness/XY format."""
    output=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                 and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    glass=source(output.inputs['Surface']) if output else None
    if not glass or glass.mute or glass.type!='BSDF_GLASS':
        return None
    color,rough,ior=(glass.inputs[k] for k in ('Color','Roughness','IOR'))
    if any(s.is_linked for s in (color,rough,ior)):
        return None
    bump=source(glass.inputs['Normal'])
    if not bump and not rough.default_value:
        return None
    packed=np.full((size,size,3),.5,dtype='<f4')
    packed[:,:,0]=rough.default_value
    if bump:
        if bump.type!='BUMP' or bump.mute or any(bump.inputs[k].is_linked
                for k in ('Strength','Distance','Normal')):
            return None
        tex=source(bump.inputs['Height'])
        if not tex or tex.type!='TEX_IMAGE' or tex.inputs['Vector'].is_linked or not tex.image:
            return None
        height=image_pixels(tex,size,box=True)@np.array([.2126,.7152,.0722],dtype='f')
        # Central differences in a unit tangent chart. Geometry-dependent
        # texture stretch and ray differentials are not available at bake time.
        gradient=np.stack([np.roll(height,1,k)-np.roll(height,-1,k) for k in (1,0)],axis=2)
        gradient*=(-.5 if bump.invert else .5)*size*bump.inputs['Distance'].default_value
        scale=1/np.sqrt(1+np.sum(gradient**2,axis=2,keepdims=True))
        strength=bump.inputs['Strength'].default_value
        xy=gradient*scale*strength
        z=1-strength+strength*scale
        packed[:,:,1:]+=.5*xy/np.maximum(1e-8,np.sqrt(np.sum(xy**2,axis=2,keepdims=True)+z*z))
    with path.open('wb') as f:
        f.write(f'PF\n{size} {size}\n-1.0\n'.encode())
        packed.tofile(f)
    return coating('glass',color.default_value[:3],ior.default_value)


def pack_gaussian_filter(path,width):
    """Use unoccupied U.w/V.w in the tenth analytic lamp, preserving legacy records."""
    if not math.isfinite(width) or width<=0:
        return False
    lines=path.read_text().splitlines()
    if len(lines)<11 or int(lines[0].split()[0])<10:
        return False
    row=lines[10].split()
    if len(row)!=16 or float(row[7])!=0 or float(row[11])!=0:
        return False
    row[7],row[11]='-1834',format(width,'.9g')
    lines[10]=' '.join(row)
    path.write_text('\n'.join(lines)+'\n')
    return True


def share_identical_maps(path):
    """Share byte-identical generated PFM paths, retaining material IDs and UVs."""
    import hashlib
    import filecmp
    seen={}
    lines=path.read_text().splitlines()
    count=0
    for i,line in enumerate(lines):
        fields=line.split()
        if len(fields)!=3 or fields[0]!='albedo-map' or not fields[2].endswith('.pfm'):
            continue
        image=path.parent/fields[2]
        if not image.is_file():
            continue
        with image.open('rb') as stream:
            digest=hashlib.blake2b(digest_size=16)
            for block in iter(lambda:stream.read(1<<20),b''):
                digest.update(block)
        first=seen.setdefault(digest.digest(),fields[2])
        if first!=fields[2] and filecmp.cmp(path.parent/first,image,shallow=False):
            lines[i]=' '.join(fields[:2]+[first])
            count+=1
    if count:
        path.write_text('\n'.join(lines)+'\n')
    return count


def constant_tiles(path,float_mix=False):
    """Only for generated layered RGB atlases, before UNORM quantization."""
    with path.open('rb') as f:
        if f.readline().strip()!=b'PF':
            return '1 1 1'
        w,h=map(int,f.readline().split())
        if w!=h or w%2 or f.readline().strip()!=b'-1.0':
            return '1 1 1'
        atlas=np.fromfile(f,'<f4').reshape(h,w,3)
    props=atlas[:h//2,:w//2]
    if props[0,0,2]!=0 or not np.all(props==props[0,0]):
        return '1 1 1'
    tag=.125 if np.any(atlas[h//2:,w//2:]) else .25
    values=props[0,0,:2]
    # When a normal/tint tile remains sampled, preserve the original
    # UNORM8 probability grid unless explicitly testing float weights.
    if tag==.125 and not float_mix:
        values=np.rint(values*255)/255
    return ' '.join(format(x,'.9g') for x in (tag,*values))

def pack_mix_normals(extra):
    """Reserve zero at code 128, with a symmetric 127-step range per side."""
    xy=extra[:,:,1:]*2-1
    peak=np.max(np.abs(xy))
    if peak>.5:
        return '.96875'
    scale=4064 if peak<=1/32 else 254
    extra[:,:,1:]=(128+xy*scale)/255
    return '.9921875' if scale==4064 else '.984375'


def pack_studio_tiles(scene, stratify=False, boost=False, fine_normals=False):
    """Classify generated, unshared Studio atlases before deduplication."""
    lines=scene.read_text().splitlines()
    counts={}
    for i,line in enumerate(lines):
        fields=line.split()
        if len(fields)!=6 or fields[0]!='material' or fields[2]!='diffuse' or not fields[1].startswith('mapStudio') or not fields[1][9:].isdigit():
            continue
        link=lines[i+1].split() if i+1<len(lines) else []
        if len(link)!=3 or link[:2]!=['albedo-map',fields[1]]:
            continue
        path=scene.parent/link[2]
        with path.open('rb') as f:
            if f.readline().strip()!=b'PF':
                continue
            w,h=map(int,f.readline().split())
            if w!=h or w%2 or f.readline().strip()!=b'-1.0':
                continue
            start=f.tell()
            atlas=np.fromfile(f,'<f4').reshape(h,w,3)
        n=w//2
        props,extra,aux=atlas[:n,:n],atlas[:n,n:],atlas[n:,n:]
        if np.any(props[:,:,2]) or not np.isfinite(atlas).all():
            continue
        rewrite=False
        if fields[3]=='0.125' and np.all(extra==np.array([1,0,.45],dtype='f')):
            # Auxiliary XY normal and tint become a single tint/XY tile.
            extra[:]=aux[:,:,[2,0,1]]
            tag=pack_mix_normals(extra) if fine_normals and boost==16 else '.96875' if boost==16 else '.9375' if boost==8 else '.875' if boost else '.625' if stratify else '.375'
            rewrite=True
        elif not np.any(aux):
            if np.all(props==props[0,0]):
                if fields[3]!='1':
                    continue
                fields[4:]=[format(x,'.9g') for x in np.rint(props[0,0,:2]*255)/255]
                tag='.25'
            elif np.all(props[:,:,1]==1) and np.all(extra[:,:,0]==.75):
                extra[:,:,0]=props[:,:,0]
                tag='.5'
                rewrite=True
            else:
                continue
        else:
            continue
        if rewrite:
            with path.open('r+b') as f:
                f.seek(start)
                atlas.tofile(f)
        fields[3]=tag
        lines[i]=' '.join(fields)
        counts[tag]=counts.get(tag,0)+1
    if counts:
        scene.write_text('\n'.join(lines)+'\n')
    return counts
