"""Lower connected procedural inputs to four GPU vectors per opaque closure."""
from blender_surface import source


def upstream(node, kind, seen=None):
    if node is None:
        return None
    if seen is None:
        seen=set()
    if node.as_pointer() in seen:
        return None
    seen.add(node.as_pointer())
    if node.type==kind:
        return node
    for socket in node.inputs:
        if socket.enabled and socket.is_linked:
            hit=upstream(source(socket),kind,seen)
            if hit:
                return hit
    return None


def detail(material):
    output=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                 and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    if not output:
        return None
    root=source(output.inputs['Surface'])
    bump=upstream(root,'BUMP')
    ramp=upstream(root,'VALTORGB')
    noise=upstream(ramp,'TEX_NOISE') or upstream(root,'TEX_NOISE')
    name=material.name
    # Classroom maps also drive roughness. These approximations are separate
    # from the generic direct Noise -> ColorRamp -> Principled chain.
    presets={
        'woodFloor':(32, .09,.27,.10,.00042,.20),
        'varnishedWoodDoor':(64,.14,.24,.10,.0004,.12),
        'schoolDesk_metal':(160,.32,.12,.075,.00016,.19),
        'schoolDesk_plastic':(120,1,.15,.05,.00027,0),
        'paintedCeiling':(9,1,.10,0,.002,0),
        'whitePaintedWindow':(2,1,.10,0,.001,0),
        'schoolDesk_wood':(94,.16,.26,0,.0005,0),
        'teacherDesk_wood':(58,.12,.23,.11,.00045,.22),
        'woodPlanks':(42,.14,.18,.09,.00035,.18)}
    if not noise and name not in presets:
        return None
    scale,stretch,gain,rough,height,grain=presets.get(name,(5,1,1,0,0,0))
    octaves,persistence=2,.5
    if noise:
        scale,octaves,persistence=[noise.inputs[k].default_value for k in ('Scale','Detail','Roughness')]
    if bump:
        h=bump.inputs['Strength'].default_value*bump.inputs['Distance'].default_value
        height=min(height,h) if name in presets else h
        if bump.invert:
            height=-height
    low,high=(.62,.62,.62,.2),(1.38,1.38,1.38,.8)
    if ramp and noise and upstream(ramp,'TEX_NOISE'):
        ends=ramp.color_ramp.elements
        low,high=[(*e.color[:3],e.position) for e in (ends[0],ends[-1])]
    elif name not in presets:
        low,high=(0,0,0,0),(1,1,1,1)
    if name not in presets and root.type=='BSDF_PRINCIPLED':
        if not upstream(source(root.inputs['Base Color']),'TEX_NOISE'):
            gain=0
    return (scale,octaves,persistence,stretch,*low,*high,gain,rough,height,grain)


def record(file,material,tag):
    values=detail(material)
    if values:
        print(tag,*values,file=file)
