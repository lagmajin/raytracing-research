"""Run only inside Blender or its bpy Python environment."""
from pathlib import Path
import math
import sys

import bpy
from mathutils import Vector


def vec(v):
    return ' '.join(f'{x:.9g}' for x in v[:3])


def material(mat):
    if not mat:
        return 'diffuse .6 .6 .6'
    color = mat.diffuse_color
    metallic, rough = mat.metallic, mat.roughness
    if mat.use_nodes:
        nodes = mat.node_tree.nodes
        output = next((n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
        if output and output.inputs['Surface'].is_linked:
            node = output.inputs['Surface'].links[0].from_node
            def value(name):
                return node.inputs[name].default_value
            if node.type=='EMISSION':
                return 'light '+vec(Vector(value('Color')[:3])*value('Strength'))
            if node.type=='BSDF_GLASS':
                return f"glass {vec(value('Color'))} {value('IOR')}"
            if node.type=='BSDF_PRINCIPLED':
                color,rough,metallic = value('Base Color'),value('Roughness'),value('Metallic')
                if value('Transmission Weight')>.5:
                    return f"glass {vec(color)} {value('IOR')}"
                emission = Vector(value('Emission Color')[:3])*value('Emission Strength')
                if emission.length:
                    return 'light '+vec(emission)
    if metallic>.5:
        return f'ggx {vec(color)} {max(.01,rough)}'
    return 'diffuse '+vec(color)


def export(source,dest):
    bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
    s = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    cam = s.camera
    if not cam or cam.data.type!='PERSP':
        raise ValueError('A perspective camera is required')
    scale = s.render.resolution_percentage/100
    w,h = [max(1,int(v*scale)) for v in (s.render.resolution_x,s.render.resolution_y)]
    m = cam.matrix_world
    eye = m.translation
    target = m @ Vector((0,0,-1))
    up = m.to_3x3() @ Vector((0,1,0))
    corners = cam.data.view_frame(scene=s)
    fov = math.degrees(2*math.atan(abs(corners[0].x/corners[0].z)))
    rows = [f'size {w} {h}',f'camera {vec(eye)} {vec(target)} {vec(up)} {fov}']
    if s.world:
        color = Vector(s.world.color)
        if s.world.use_nodes:
            bg = next((n for n in s.world.node_tree.nodes if n.type=='BACKGROUND'),None)
            if bg:
                color = Vector(bg.inputs[0].default_value[:3])*bg.inputs[1].default_value
        rows.append('env '+vec(color))
    ids = {}
    for i,instance in enumerate(graph.object_instances):
        obj = instance.object
        if obj.hide_render: continue
        matrix = instance.matrix_world.copy()
        if obj.type=='LIGHT':
            light = obj.data
            if light.type not in ('AREA','POINT') or light.energy<=0: continue
            x = light.size if light.type=='AREA' else max(.02,2*light.shadow_soft_size)
            y = light.size_y if light.type=='AREA' and light.shape in ('RECTANGLE','ELLIPSE') else x
            u = matrix.to_3x3() @ Vector((x,0,0))
            v = matrix.to_3x3() @ Vector((0,-y,0))
            rgb = Vector(light.color)*light.energy/(math.pi*max(1e-8,u.cross(v).length))
            rows.extend([f'material l{i} light {vec(rgb)}',
                         f'quad l{i} {vec(matrix.translation-(u+v)/2)} {vec(u)} {vec(v)}'])
        if obj.type not in ('MESH','CURVE','FONT','SURFACE'): continue
        mesh = obj.to_mesh()
        try:
            mesh.calc_loop_triangles()
            if not mesh.loop_triangles: continue
            name = f'mesh{i}.obj'
            with (dest.parent/name).open('w') as f:
                for vertex in mesh.vertices:
                    f.write('v '+vec(matrix @ vertex.co)+'\n')
                last = None
                for tri in mesh.loop_triangles:
                    idx = tri.material_index
                    mat = obj.material_slots[idx].material if idx<len(obj.material_slots) else None
                    if mat not in ids:
                        ids[mat] = f'm{len(ids)}'
                        rows.append(f'material {ids[mat]} {material(mat)}')
                    if last!=ids[mat]:
                        last = ids[mat]
                        f.write(f'usemtl {last}\n')
                    f.write('f '+' '.join(str(j+1) for j in tri.vertices)+'\n')
            rows.append(f'obj {last} {name}')
        finally:
            obj.to_mesh_clear()
    dest.write_text('\n'.join(rows)+'\n')


if __name__=='__main__':
    export(*map(Path,sys.argv[sys.argv.index('--')+1:]))
