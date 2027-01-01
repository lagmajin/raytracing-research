"""Evaluate view-independent Blender color graphs on an isolated UV square."""
import numpy as np
from blender_surface import source


def uv_color(material):
    if not material.use_nodes:
        return None
    out = next((n for n in material.node_tree.nodes if n.type == 'OUTPUT_MATERIAL'
                and n.is_active_output and n.target in ('ALL', 'CYCLES')), None)
    shader = source(out.inputs['Surface']) if out else None
    if not shader or shader.type != 'BSDF_DIFFUSE' or shader.mute:
        return None
    color = source(shader.inputs['Color'])
    if not color or color.type not in ('HUE_SAT', 'MIX'):
        return None
    stack = [shader.inputs['Color']]
    seen = set()
    while stack:
        socket = stack.pop()
        if not socket.is_linked:
            continue
        link = socket.links[0]
        node = link.from_node
        if node.type == 'TEX_COORD' and link.from_socket.name != 'UV':
            return None
        if node in seen:
            continue
        seen.add(node)
        if node.mute or node.type not in ('HUE_SAT', 'MIX', 'TEX_IMAGE', 'TEX_COORD',
                'TEX_NOISE', 'MAPPING', 'VALTORGB', 'MATH', 'INVERT', 'CURVE_RGB', 'RGB', 'VALUE'):
            return None
        if node.type == 'TEX_NOISE' and not node.inputs['Vector'].is_linked:
            return None
        if node.type == 'TEX_IMAGE' and (not node.image or node.projection != 'FLAT'
                or node.extension != 'REPEAT' or node.image.source not in ('FILE', 'GENERATED')):
            return None
        stack.extend(node.inputs)
    return shader.name if any(n.type == 'TEX_IMAGE' for n in seen) else None


def bake_uv(material, shader, size=512):
    import bpy
    # Never bake lighting, geometry, or a view of the source scene.
    window = bpy.context.window
    original = window.scene
    scene = bpy.data.scenes.new('Studio RGB')
    obj = mesh = mat = img = None
    try:
        window.scene = scene
        scene.render.engine = 'CYCLES'
        scene.cycles.samples = 1
        scene.cycles.use_denoising = False
        bpy.ops.mesh.primitive_plane_add(size=1)
        obj = bpy.context.object
        mesh = obj.data
        mat = material.copy()
        obj.data.materials.append(mat)
        tree = mat.node_tree
        color = tree.nodes[shader].inputs['Color'].links[0].from_socket
        emit = tree.nodes.new('ShaderNodeEmission')
        out = tree.nodes.new('ShaderNodeOutputMaterial')
        out.is_active_output = True
        tree.links.new(color, emit.inputs['Color'])
        tree.links.new(emit.outputs[0], out.inputs['Surface'])
        target = tree.nodes.new('ShaderNodeTexImage')
        img = bpy.data.images.new('Studio linear', size, size, float_buffer=True)
        target.image = img
        tree.nodes.active = target
        if 'FINISHED' not in bpy.ops.object.bake(type='EMIT', margin=0):
            raise RuntimeError('UV color bake failed')
        data = np.empty(size*size*4, dtype=np.float32)
        img.pixels.foreach_get(data)
        return data.reshape(size, size, 4)[:,:,:3].clip(0, 1)
    finally:
        window.scene = original
        if obj:
            bpy.data.objects.remove(obj, do_unlink=True)
        if mesh:
            bpy.data.meshes.remove(mesh)
        if mat:
            bpy.data.materials.remove(mat)
        if img:
            bpy.data.images.remove(img)
        bpy.data.scenes.remove(scene)
