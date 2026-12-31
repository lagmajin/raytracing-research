"""Blender perspective film gate, expressed as a square-pixel horizontal FOV."""
import math


def background(scene):
    """Constant world radiance. A disabled Background needs no color graph."""
    world=scene.world
    if world is None:
        return (0,0,0)
    if world.use_nodes:
        for node in world.node_tree.nodes:
            if node.type!='OUTPUT_WORLD' or not node.is_active_output:
                continue
            socket=node.inputs['Surface']
            if not socket.is_linked:
                return (0,0,0)
            bg=socket.links[0].from_node
            if bg.type=='BACKGROUND' and not bg.inputs['Strength'].is_linked:
                strength=bg.inputs['Strength'].default_value
                if strength==0:
                    return (0,0,0)
                if not bg.inputs['Color'].is_linked:
                    return tuple(strength*v for v in bg.inputs['Color'].default_value[:3])
        print('Unsupported world shader, using World color')
    return tuple(world.color)


def film_gate(scene, size=None):
    r=scene.render
    camera=scene.camera.data
    if camera.type!='PERSP' or camera.shift_x or camera.shift_y:
        raise ValueError('Only centered perspective cameras are supported')
    if size is None:
        scale=r.resolution_percentage/100
        width=max(1,int(r.resolution_x*scale))
        height=max(1,int(r.resolution_y*scale))
        # Preserve the physical gate for non-square source pixels.
        width=max(1,round(width*r.pixel_aspect_x/r.pixel_aspect_y))
    else:
        width,height=size
        if min(width,height)<1:
            raise ValueError('Positive output dimensions required')
    old=r.resolution_x,r.resolution_y,r.pixel_aspect_x,r.pixel_aspect_y
    try:
        r.resolution_x,r.resolution_y=width,height
        r.pixel_aspect_x=r.pixel_aspect_y=1
        if (r.resolution_x,r.resolution_y)!=(width,height):
            raise ValueError('Resolution outside the Blender camera range')
        corners=camera.view_frame(scene=scene)
        fov=math.degrees(2*math.atan(max(abs(v.x/v.z) for v in corners)))
    finally:
        r.resolution_x,r.resolution_y,r.pixel_aspect_x,r.pixel_aspect_y=old
    return width,height,fov
