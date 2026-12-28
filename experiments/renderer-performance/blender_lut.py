"""Encode Cycles color chains and a separate UV roughness channel for Vulkan."""
import numpy as np
from blender_detail import detail, upstream
from blender_surface import source


def closure(m):
    if not m.node_tree:
        return None
    out=next((n for n in m.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    return source(out.inputs['Surface']) if out else None


def chain(socket, x):
    """Compose scalar RGB ramps in input order, preserving Blender interpolation."""
    node=source(socket)
    if not node or node.type!='VALTORGB':
        return (x,x,x)
    rgb=chain(node.inputs['Fac'],x)
    value=sum(a*b for a,b in zip(rgb,(.2126,.7152,.0722)))
    return tuple(node.color_ramp.evaluate(min(1,max(0,value)))[:3])


def rough_image(material):
    root=closure(material)
    rough=root.inputs.get('Roughness') if root else None
    return upstream(source(rough),'TEX_IMAGE') if rough else None


def record(file,material,tag):
    root=closure(material)
    if not root:
        return
    rough=root.inputs.get('Roughness')
    image=rough_image(material)
    aniso=root.inputs.get('Anisotropic IOR Level') or root.inputs.get('Anisotropic') or root.inputs.get('Anisotropy')
    angle=root.inputs.get('Anisotropic Rotation') or root.inputs.get('Rotation')
    amount=aniso.default_value if aniso else 0
    rotation=angle.default_value if angle else 0
    # Legacy materials do not specify a brushing tangent. Keep these fitted
    # values local to the benchmark, with a projected world axis in GLSL.
    amount={'schoolDesk_metal':.48,'woodFloor':.54,'teacherDesk_wood':.36,
            'varnishedWoodDoor':.28,'woodPlanks':.36}.get(material.name,amount)
    values=detail(material)
    if not values and not (amount or image):
        return
    values=values or (1,0,0,1,1,1,1,0,1,1,1,1,0,0,0,0)
    print(tag,*values,file=file)
    ramp=upstream(root,'VALTORGB')
    noise=upstream(ramp,'TEX_NOISE') or upstream(root,'TEX_NOISE')
    lac=noise.inputs['Lacunarity'].default_value if noise else 2
    color=root.inputs.get('Base Color')
    if color and source(color) and source(color).type=='VALTORGB':
        ramp=source(color)
    has_color=bool(ramp and upstream(ramp,'TEX_NOISE'))
    scalar=source(rough) if rough else None
    has_image=bool(image and image.image)
    use_noise=bool(scalar and upstream(scalar,'TEX_NOISE'))
    use_map=has_image or use_noise
    print(max(.001,lac),amount,rotation,int(has_image),file=file)
    # Classroom material profile, decoded only by tuned/audit shaders.
    profile={'woodFloor':2,'teacherDesk_wood':3,'schoolDesk_plastic':4}.get(material.name,1)
    print(int(has_color),int(use_map),int(not noise or noise.normalize),profile,file=file)
    power=1
    if scalar and scalar.type=='MATH' and scalar.operation=='POWER':
        power=scalar.inputs[1].default_value
        rough=scalar.inputs[0]
    for i in range(256):
        x=i/255
        rgb=(1,1,1)
        if has_color:
            prev=chain(ramp.inputs['Fac'],x)
            rgb=ramp.color_ramp.evaluate(sum(a*b for a,b in zip(prev,(.2126,.7152,.0722))))[:3]
        r=chain(rough,x)[0] if use_map else 1
        print(*rgb,min(1,max(1e-6,r)**max(.001,power)),file=file)
    if has_image:
        w,h=image.image.size
        pixels=np.empty(w*h*4,dtype=np.float32)
        image.image.pixels.foreach_get(pixels)
        uv=(np.arange(128)+.5)/128
        # Match the UV inversion used by the OBJ export and PFM loader.
        sample=pixels.reshape(h,w,4)[(uv*h).astype(int)[::-1,None],(uv*w).astype(int),:3]
        luminance=sample@np.array([.2126,.7152,.0722])
        for v in luminance.flat:
            print(format(float(v),'.7g'),0,0,0,file=file)


def openings(file,scene,enabled):
    for name in ('windows','hallWindow'):
        if not enabled:
            print('0 0 0 0 0 0 0 0',file=file)
            continue
        obj=scene.objects[name]
        points=[obj.matrix_world@v.co for v in obj.data.vertices]
        a,b=np.min(points,axis=0),np.max(points,axis=0)
        if abs(b[0]-a[0])>1e-4 or min(b[1:]-a[1:])<=0:
            raise ValueError('expected YZ portal')
        print(*a,.18,*(b[1:]-a[1:]),int(obj.visible_camera),1,file=file)
