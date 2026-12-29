"""Convert evaluated Blender hair paths to tapered, camera-facing OBJ ribbons."""
from mathutils import Vector


def ribbon(file, eye, points, radii, index):
    if len(points)<2:
        return index
    prev=None
    for j,(p,r) in enumerate(zip(points,radii)):
        direction=points[min(j+1,len(points)-1)]-points[max(j-1,0)]
        side=direction.cross(eye-p)
        if side.length_squared<1e-20:
            side=prev if prev is not None else Vector((1,0,0))
        else:
            side.normalize()
        if prev is not None and side.dot(prev)<0:
            side.negate()
        prev=side
        for q in (p-side*r,p+side*r):
            print('v',*q,file=file)
        if j:
            print('f',index-1,index,index+1,file=file)
            print('f',index+1,index,index+2,file=file)
        index+=2
    return index


def export_hair(graph,eye,path,out,segments=16):
    if not 1<=segments<=256:
        raise ValueError('invalid strand subdivision')
    groups=0
    for inst in graph.object_instances:
        obj=inst.object
        if obj.hide_render or not inst.show_self:
            continue
        for ps in obj.particle_systems if obj.type=='MESH' else ():
            a=ps.settings
            if a.type!='HAIR' or a.render_type!='PATH':
                continue
            if any(m.type=='PARTICLE_SYSTEM' and m.particle_system==ps and not m.show_render
                   for m in obj.modifiers):
                continue
            slot=a.material-1
            mat=obj.material_slots[slot].material if 0<=slot<len(obj.material_slots) else None
            def strands(ps=ps,a=a):
                parents=len(ps.particles)
                start=parents if len(ps.child_particles) and not a.use_parent_particles else 0
                steps=1<<a.display_step
                n=min(segments,steps)
                radii=[.5*a.radius_scale*(a.root_radius+(a.tip_radius-a.root_radius)*j/n)
                       for j in range(n+1)]
                for i in range(start,parents+len(ps.child_particles)):
                    pts=[ps.co_hair(obj,particle_no=i,step=round(j*steps/n)) for j in range(n+1)]
                    if any(p.length_squared for p in pts):
                        yield pts,radii
            groups+=1
            write_group(out,path,eye,groups,mat,strands())
        if obj.type=='CURVES':
            mesh=obj.data
            transform=inst.matrix_world.copy()
            scale=transform.to_scale().length/(3**.5)
            def paths():
                for curve in mesh.curves:
                    yield ([transform@p.position for p in curve.points],
                           [p.radius*scale for p in curve.points])
            groups+=1
            write_group(out,path,eye,groups,obj.active_material,paths())


def write_group(out,path,eye,index,mat,strands):
    tag='strand'+str(index)
    target=path.with_name(path.stem+'-'+tag+'.obj')
    color=mat.diffuse_color[:3] if mat else (.15,.08,.04)
    transmission=None
    if mat and mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type=='BSDF_HAIR' and node.component=='Reflection':
                color=node.inputs['Color'].default_value[:3]
            if node.type=='BSDF_HAIR' and node.component=='Transmission':
                transmission=node.inputs['Color'].default_value[:3]
    count=offset=0
    with target.open('w',encoding='utf8',newline='\n') as file:
        for points,radii in strands:
            offset=ribbon(file,eye,points,radii,offset)
            count+=1
    if offset:
        print('material',tag,'hair',*color,'transmit',*(transmission or color),file=out)
        print('obj',tag,target.name,file=out)
    print(tag,count,'paths',offset,'vertices')
