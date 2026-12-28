"""Classroom geometry workload with optional authored textures and proxy lighting."""
from contextlib import ExitStack
import argparse
from pathlib import Path
import math
import numpy as np
import bpy
from mathutils import Vector, Matrix, Euler

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--classroom',action='store_true',help='Classroom UV maps and proxy emitters')
parser.add_argument('--warm-room',action='store_true',help='warm daylight transport and contrast-preserving wood maps')
parser.add_argument('--photographic',action='store_true',help='Classroom sun, aperture and coated wood')
args=parser.parse_args()
if args.warm_room:
    args.photographic=True
if args.photographic:
    args.classroom=True
bpy.ops.wm.open_mainfile(filepath=str(args.scene.resolve()),load_ui=False,use_scripts=False)
s=bpy.context.scene
cam=s.camera
eye=cam.matrix_world.translation
rot=cam.matrix_world.to_quaternion()
target=eye+rot@Vector((0,0,-1))
up=rot@Vector((0,1,0))
if cam.data.type!='PERSP' or cam.data.shift_x or cam.data.shift_y:
    raise ValueError('requires centered perspective camera')


def xyz(v):
    return ' '.join(format(f,'.9g') for f in v)


args.output.parent.mkdir(parents=True,exist_ok=True)
def texture(m):
    if not m.node_tree:
        return None
    targets=('blackBoard','drawing','woodFloor','woodPlanks','worldMap','schoolDesk_wood',
             'teacherDesk_wood','cork','varnishedWoodDoor','leatherChair_leather')
    if not m.name.startswith(targets):
        return None
    return next((n.image for n in m.node_tree.nodes if n.type=='TEX_IMAGE' and n.image
                 and n.image.name not in ('checker','base_paintedPlasterWall.jpg')),None)


def write_map(image,path,grain):
    w,h=image.size
    data=np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(data)
    stride=max(1,math.ceil(max(w,h)/2048))
    rgb=data.reshape(h,w,4)[::stride,::stride,:3].clip(0,1)
    if grain:
        # Increase variation in linear reflectance without tinting neutral grain.
        mean=rgb.mean((0,1),dtype=np.float64).astype(np.float32)
        rgb=np.clip(mean+1.55*(rgb-mean),0,1)
    with path.open('wb') as f:
        f.write(f'PF\n{rgb.shape[1]} {rgb.shape[0]}\n-1.0\n'.encode())
        rgb.astype('<f4').tofile(f)


with ExitStack() as stack:
    out=stack.enter_context(args.output.open('w',encoding='utf8',newline='\n'))
    if args.classroom:
        objpath=args.output.with_suffix('.obj')
        geometry=stack.enter_context(objpath.open('w',encoding='utf8',newline='\n'))
        maps={}
        mappings={}
        offset=0
    print('size 1920 1080',file=out)
    print('camera',xyz(eye),xyz(target),xyz(up),math.degrees(cam.data.angle_x),file=out)
    print('material fallback diffuse .5 .5 .5',file=out)
    if args.photographic:
        dof=cam.data.dof
        if dof.use_dof:
            focus=(dof.focus_object.matrix_world.translation-eye).dot(target-eye) if dof.focus_object else dof.focus_distance
            radius=cam.data.lens/(2000*dof.aperture_fstop*s.unit_settings.scale_length)
            if focus<=0 or dof.aperture_ratio!=1 or dof.aperture_rotation!=0:
                raise ValueError('expected axial focus and unrotated aperture')
            print('aperture',radius,'\nfocus',focus,'\naperture-blades',dof.aperture_blades,file=out)
        if (s.view_settings.view_transform,s.view_settings.look,s.view_settings.exposure,s.view_settings.gamma)!=('Standard','None',0,1):
            raise ValueError('expected Classroom Standard view')
        # Finite equal-solid-angle square approximating the solar disc. Use
        # the Blender -Z direction and emission node strength, in scene units.
        sun=next(o for o in s.objects if o.type=='LIGHT' and o.data.type=='SUN' and not o.hide_render)
        ray=sun.matrix_world.to_quaternion()@Vector((0,0,-1))
        strength=next(n for n in sun.data.node_tree.nodes if n.type=='EMISSION').inputs['Strength'].default_value
        omega=2*math.pi*(1-math.cos(sun.data.angle/2))
        distance=1500.
        side=distance*math.sqrt(omega)
        u=ray.orthogonal().normalized()*side
        v=ray.cross(u)
        center=Vector((0,0,1.5))-distance*ray
        print('env 5.4 4.65 3.9' if args.warm_room else 'env 3.7 3.8 4.1',file=out)
        print('material sun light',xyz(Vector((1,.92,.82))*(.09*strength/omega)),file=out)
        print('quad sun',xyz(center-(u+v)*.5),xyz(u),xyz(v),file=out)
    lamp='215 194 166' if args.classroom else '155 147 132'
    print('material testLight light','265 227 183' if args.photographic else lamp,file=out)
    if args.classroom:
        shade=args.output.with_suffix('.mtlx')
        shade.write_text('<materialx version="1.38"><constant name="shade" type="color3">'
                         '<input name="value" type="color3" value="6,5.4,4.8"/></constant></materialx>')
        print('material glow materialx',shade.name,'shade',file=out)
        print('material daylight light 6.5 6.5 7.2',file=out)
        print('material chalklight light 4.5 4.2 3.6',file=out)
    colors={}
    count=0
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        obj=inst.object
        if obj.type!='MESH' or obj.hide_render or not inst.show_self:
            continue
        mesh=obj.data
        matrix=inst.matrix_world.copy()
        verts=[matrix@v.co for v in mesh.vertices]
        if args.classroom and verts and obj.material_slots:
            name=obj.material_slots[0].name
            if args.photographic and name in ('dayLight_portal','wallClock_Glass'):
                continue
            if name in ('dayLight_portal','blackBoardLight'):
                lo=Vector(min(v[i] for v in verts) for i in range(3))
                hi=Vector(max(v[i] for v in verts) for i in range(3))
                if name=='blackBoardLight':
                    print('quad chalklight',xyz(Vector((lo.x,hi.y,lo.z))),hi.x-lo.x,0,0,0,lo.y-hi.y,0,file=out)
                else:
                    right=lo.x>0
                    print('quad daylight',lo.x,hi.y if right else lo.y,lo.z,
                          0,(lo.y-hi.y if right else hi.y-lo.y),0,0,0,hi.z-lo.z,file=out)
                continue
        if any(slot.name=='ceillingLamp_light' for slot in obj.material_slots) and verts:
            center=sum(verts,Vector())/len(verts)
            side=.19 if args.classroom else .32
            corner=Vector((center.x-side/2,center.y+side/2,min(p.z for p in verts)-.002))
            print('quad testLight',xyz(corner),side,0,0,0,-side,0,file=out)
        slots=[]
        for slot in obj.material_slots:
            m=slot.material
            if not m:
                slots.append('fallback')
                continue
            color=tuple(min(.95,max(.01,v)) for v in m.diffuse_color[:3])
            if m.name=='blackBoard':
                color=(.045,.052,.047)
            if args.photographic and m.name in ('schoolDesk_plastic','schoolDesk_metal'):
                # Approximate the authored diffuse/glossy mix and noise tint.
                if m.name not in maps:
                    tag='coat'+str(len(maps))
                    maps[m.name]=tag
                    value='.26 .17 .105 .25' if m.name=='schoolDesk_plastic' else '.12 .105 .095 .19'
                    print('material',tag,'varnish',value,file=out)
                slots.append(maps[m.name])
                continue
            if args.classroom and m.name=='ceillingLamp_light':
                slots.append('glow')
                continue
            image=texture(m) if args.classroom and mesh.uv_layers.active else None
            if image:
                if m.name not in maps:
                    tag='map'+str(len(maps))
                    maps[m.name]=tag
                    path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                    write_map(image,path,args.warm_room and 'wood' in m.name.lower())
                    wood='wood' in m.name.lower()
                    finish='varnish .64 .55 .46 .28'
                    if args.photographic:
                        finish='varnish .42 .32 .24 .19' if 'Desk' in m.name else 'varnish .42 .36 .30 .25'
                    if args.warm_room:
                        finish='varnish .32 .28 .24 .18'
                    if args.photographic and m.name=='schoolDesk_wood':
                        # Source desks use a diffuse closure. Approximate the
                        # random blend by choosing one authored mapping per instance.
                        finish='diffuse .36 .27 .20' if args.warm_room else 'diffuse .29 .26 .23'
                        mappings[tag]=[]
                        for node in m.node_tree.nodes:
                            if node.type=='MAPPING' and node.vector_type=='TEXTURE':
                                loc,rot,scale=(socket.default_value for socket in node.inputs[1:4])
                                mappings[tag].append(Matrix.LocRotScale(Vector(loc),Euler(rot),Vector(scale)).inverted())
                    print('material',tag,finish if wood else 'diffuse 1 1 1',file=out)
                    print('albedo-map',tag,path.name,file=out)
                slots.append(maps[m.name])
                continue
            if color not in colors:
                colors[color]='m'+str(len(colors))
                print('material',colors[color],'diffuse',xyz(color),file=out)
            slots.append(colors[color])
        pattern=int(inst.random_id)
        for tri in mesh.loop_triangles:
            a,b,c=(verts[i] for i in tri.vertices)
            u,v=b-a,c-a
            if u.cross(v).length<1e-10:
                continue
            name=slots[tri.material_index] if tri.material_index<len(slots) else 'fallback'
            if args.classroom and name.startswith('map'):
                print('usemtl',name,file=geometry)
                for pt,index in zip((a,b,c),tri.loops):
                    uv=mesh.uv_layers.active.data[index].uv
                    if mappings.get(name):
                        options=mappings[name]
                        uv=options[pattern%len(options)]@Vector((uv.x,uv.y,0))
                    print('v',xyz(pt),file=geometry)
                    print('vt',uv.x,1-uv.y,file=geometry)
                print('f',*(f'{j}/{j}' for j in range(offset+1,offset+4)),file=geometry)
                offset+=3
            else:
                print('triangle',name,xyz(a),xyz(u),xyz(v),file=out)
            count+=1
    if args.classroom and offset:
        geometry.close()
        print('obj fallback',objpath.name,file=out)
        print('mapped triangles',offset//3,maps)
print('triangles',count,'colors',len(colors))
