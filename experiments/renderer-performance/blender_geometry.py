"""Classroom geometry workload with optional authored textures and proxy lighting."""
from contextlib import ExitStack
import argparse
from pathlib import Path
import math
import numpy as np
import bpy
from mathutils import Vector

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
parser.add_argument('--classroom',action='store_true',help='Classroom UV maps and proxy emitters')
args=parser.parse_args()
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


def write_map(image,path):
    w,h=image.size
    data=np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(data)
    stride=max(1,math.ceil(max(w,h)/2048))
    rgb=data.reshape(h,w,4)[::stride,::stride,:3].clip(0,1)
    with path.open('wb') as f:
        f.write(f'PF\n{rgb.shape[1]} {rgb.shape[0]}\n-1.0\n'.encode())
        rgb.astype('<f4').tofile(f)


with ExitStack() as stack:
    out=stack.enter_context(args.output.open('w',encoding='utf8',newline='\n'))
    if args.classroom:
        objpath=args.output.with_suffix('.obj')
        geometry=stack.enter_context(objpath.open('w',encoding='utf8',newline='\n'))
        maps={}
        offset=0
    print('size 1920 1080',file=out)
    print('camera',xyz(eye),xyz(target),xyz(up),math.degrees(cam.data.angle_x),file=out)
    print('material fallback diffuse .5 .5 .5',file=out)
    print('material testLight light', '215 194 166' if args.classroom else '155 147 132',file=out)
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
            if args.classroom and m.name=='ceillingLamp_light':
                slots.append('glow')
                continue
            image=texture(m) if args.classroom and mesh.uv_layers.active else None
            if image:
                if m.name not in maps:
                    tag='map'+str(len(maps))
                    maps[m.name]=tag
                    path=args.output.with_name(args.output.stem+'-'+tag+'.pfm')
                    write_map(image,path)
                    wood='wood' in m.name.lower()
                    print('material',tag,'varnish .64 .55 .46 .28' if wood else 'diffuse 1 1 1',file=out)
                    print('albedo-map',tag,path.name,file=out)
                slots.append(maps[m.name])
                continue
            if color not in colors:
                colors[color]='m'+str(len(colors))
                print('material',colors[color],'diffuse',xyz(color),file=out)
            slots.append(colors[color])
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
