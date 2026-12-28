"""Classroom geometry workload for rt. Uses viewport colors and a test ceiling emitter."""
import argparse
from pathlib import Path
import math
import bpy
from mathutils import Vector

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('scene',type=Path)
parser.add_argument('output',type=Path)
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
with args.output.open('w',encoding='utf8',newline='\n') as out:
    print('size 1920 1080',file=out)
    print('camera',xyz(eye),xyz(target),xyz(up),math.degrees(cam.data.angle_x),file=out)
    print('material fallback diffuse .5 .5 .5',file=out)
    print('material testLight light 155 147 132',file=out)
    colors={}
    count=0
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        obj=inst.object
        if obj.type!='MESH' or obj.hide_render or not inst.show_self:
            continue
        mesh=obj.data
        matrix=inst.matrix_world.copy()
        verts=[matrix@v.co for v in mesh.vertices]
        if any(slot.name=='ceillingLamp_light' for slot in obj.material_slots) and verts:
            center=sum(verts,Vector())/len(verts)
            corner=Vector((center.x-.16,center.y+.16,min(p.z for p in verts)-.002))
            print('quad testLight',xyz(corner),'.32 0 0 0 -.32 0',file=out)
        slots=[]
        for slot in obj.material_slots:
            m=slot.material
            if not m:
                slots.append('fallback')
                continue
            color=tuple(min(.95,max(.01,v)) for v in m.diffuse_color[:3])
            if m.name=='blackBoard':
                color=(.045,.052,.047)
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
            print('triangle',name,xyz(a),xyz(u),xyz(v),file=out)
            count+=1
print('triangles',count,'colors',len(colors))
