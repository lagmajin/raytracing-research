"""Run only inside Blender or its bpy Python environment."""
from pathlib import Path
import math
import sys

import numpy as np
import bpy
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'experiments/renderer-performance'))
from blender_surface import surface, scalar, albedo, source
from studio_hair import export_hair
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


def texture(image, path, hdr=False):
    w,h = image.size
    if not w or not h:
        raise ValueError(f'Missing Blender texture: {image.name}')
    pixels = np.empty(len(image.pixels),np.float32)
    image.pixels.foreach_get(pixels)
    rgb = pixels.reshape(h,w,-1)[:,:,:3]
    if rgb.shape[2]!=3 or not np.isfinite(rgb).all():
        raise ValueError('Invalid Blender RGB texture')
    with path.open('wb') as file:
        file.write(f'PF\n{w} {h}\n-1\n'.encode())
        np.clip(rgb,0,None if hdr else 1).astype('<f4').tofile(file)


def emitter(rows, instance, index, center, radius):
    data = instance.object.data
    matrix = instance.matrix_world
    color = Vector(data.color)*data.energy
    if data.use_nodes:
        output = next((n for n in data.node_tree.nodes if n.type=='OUTPUT_LIGHT' and n.is_active_output),None)
        shader = output and source(output.inputs['Surface'])
        if shader and shader.type=='EMISSION':
            try:
                tint,_ = albedo(shader.inputs['Color'])
                color = Vector([a*b for a,b in zip(color,tint)])*scalar(shader.inputs['Strength'])
            except ValueError:
                pass
    if color.length==0: return
    pos = matrix.translation
    orient = matrix.to_quaternion()
    def panel(origin,u,v):
        rows.append(f'quad l{index} {vec(origin-(u+v)/2)} {vec(u)} {vec(v)}')
    if data.type=='POINT':
        # Six outward faces share the total flux, avoiding an arbitrary down direction.
        size = max(.002,2*data.shadow_soft_size)
        axes = [Vector(v)*size for v in [(1,0,0),(0,1,0),(0,0,1)]]
        rows.append(f'material l{index} light {vec(color/(6*math.pi*size*size))}')
        for j,axis in enumerate(axes):
            for sign in (-1,1):
                panel(pos+axis*(sign*.5),axes[(j+1)%3],axes[(j+2)%3]*sign)
        return
    if data.type=='SUN':
        # Finite distant source. Its projected solid angle sets the irradiance.
        distance = 100*radius
        pos = center+orient@Vector((0,0,distance))
        x = y = max(.001,2*math.tan(min(data.angle,1.5)/2))*distance
        radiance = color*(distance*distance/(x*y))
    else:
        x = max(.002,data.size if data.type=='AREA' else 2*data.shadow_soft_size)
        y = data.size_y if data.type=='AREA' and data.shape in ('RECTANGLE','ELLIPSE') else x
        radiance = color/(math.pi*x*y)
    rows.append(f'material l{index} light {vec(radiance)}')
    panel(pos,orient@Vector((x,0,0)),orient@Vector((0,-y,0)))


def export(input_path,dest):
    bpy.ops.wm.open_mainfile(filepath=str(input_path),load_ui=False,use_scripts=False)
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
        env = source(bg.inputs[0]) if s.world.use_nodes and bg else None
        if env and env.type=='TEX_ENVIRONMENT' and env.image and bg.inputs[1].default_value>0:
            texture(env.image,dest.parent/'sky.pfm',True)
            rows.append(f'envmap sky.pfm {bg.inputs[1].default_value}')
        else:
            rows.append('env '+vec(color))
    ids = {}
    textures = {}
    radius = max([1.]+[(item.matrix_world@Vector(p)-eye).length
                  for item in graph.object_instances if item.object.type=='MESH'
                  for p in item.object.bound_box])
    for i,instance in enumerate(graph.object_instances):
        obj = instance.object
        if obj.hide_render: continue
        matrix = instance.matrix_world.copy()
        if obj.type=='LIGHT':
            emitter(rows,instance,i,eye,radius)
        if obj.type not in ('MESH','CURVE','FONT','SURFACE'): continue
        mesh = obj.to_mesh()
        try:
            mesh.calc_loop_triangles()
            if not mesh.loop_triangles: continue
            name = f'mesh{i}.obj'
            with (dest.parent/name).open('w') as f:
                for vertex in mesh.vertices:
                    f.write('v '+vec(matrix @ vertex.co)+'\n')
                uv = mesh.uv_layers.active
                if uv:
                    for point in uv.data:
                        f.write(f'vt {point.uv.x} {1-point.uv.y}\n')
                last = None
                for tri in mesh.loop_triangles:
                    idx = tri.material_index
                    mat = obj.material_slots[idx].material if idx<len(obj.material_slots) else None
                    if mat not in ids:
                        ids[mat] = f'm{len(ids)}'
                        fallback = material(mat)
                        graph_value = surface(mat) if mat and not fallback.startswith('light ') else None
                        definition,image = graph_value or (fallback,None)
                        rows.append(f'material {ids[mat]} {definition}')
                        if image:
                            if image not in textures:
                                textures[image] = f'texture{len(textures)}.pfm'
                                texture(image,dest.parent/textures[image])
                            rows.append(f'albedo-map {ids[mat]} {textures[image]}')
                    if last!=ids[mat]:
                        last = ids[mat]
                        f.write(f'usemtl {last}\n')
                    indices = [f'{j+1}/{k+1}' if uv else str(j+1) for j,k in zip(tri.vertices,tri.loops)]
                    f.write('f '+' '.join(indices)+'\n')
            rows.append(f'obj {last} {name}')
        finally:
            obj.to_mesh_clear()
    dest.write_text('\n'.join(rows)+'\n')
    with dest.open('a',encoding='utf8') as output:
        export_hair(graph,eye,dest,output)


if __name__=='__main__':
    export(*map(Path,sys.argv[sys.argv.index('--')+1:]))
