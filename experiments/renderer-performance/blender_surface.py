"""Translate a small linked Blender surface graph into existing room closures."""


def source(socket):
    return socket.links[0].from_node if socket.is_linked else None


def scalar(socket):
    n=source(socket)
    if n is None:
        return float(socket.default_value)
    if n.type=='VALUE':
        return n.outputs[0].default_value
    if n.type=='MATH' and n.operation in ('MULTIPLY','ADD','SUBTRACT'):
        a,b=map(scalar,n.inputs[:2])
        x={'MULTIPLY':a*b,'ADD':a+b,'SUBTRACT':a-b}[n.operation]
        return min(1,max(0,x)) if n.use_clamp else x
    raise ValueError(n.type)


def albedo(socket):
    n=source(socket)
    if n is None:
        return tuple(socket.default_value[:3]),None
    if n.type=='RGB':
        return tuple(n.outputs[0].default_value[:3]),None
    if n.type=='TEX_IMAGE' and n.image and socket.links[0].from_socket.name=='Color':
        return (1,1,1),n.image
    if n.type=='MIX' and n.data_type=='RGBA' and n.blend_type in ('MIX','MULTIPLY'):
        f=scalar(n.inputs[0])
        if n.clamp_factor:
            f=min(1,max(0,f))
        a,ia=albedo(n.inputs[6])
        b,ib=albedo(n.inputs[7])
        if ib or (ia and n.blend_type!='MULTIPLY'):
            raise ValueError('nonseparable image mix')
        return tuple(x*(1-f)+f*(x*y if n.blend_type=='MULTIPLY' else y) for x,y in zip(a,b)),ia
    raise ValueError(n.type)


def coating(kind,color,param=None):
    return ' '.join([kind]+[format(min(1,max(0,v)),'.8g') for v in color]+
                    ([] if param is None else [format(param,'.8g')]))


def surface(material):
    if not material.use_nodes:
        return None
    output=next((n for n in material.node_tree.nodes if n.type=='OUTPUT_MATERIAL'
                 and n.is_active_output and n.target in ('ALL','CYCLES')),None)
    if not output:
        return None
    n=source(output.inputs['Surface'])
    if not n:
        return None
    try:
        if n.type=='MIX_SHADER':
            f=scalar(n.inputs[0])
            a,b=source(n.inputs[1]),source(n.inputs[2])
            if not a or not b:
                return None
            if b.type=='BSDF_DIFFUSE':
                a,b,f=b,a,1-f
            if a.type!='BSDF_DIFFUSE' or b.type!='BSDF_GLOSSY' or not 0<f<1:
                return None
            rgb,image=albedo(a.inputs['Color'])
            rough=scalar(b.inputs['Roughness'])
            return coating('varnish',[v*(1-f) for v in rgb],max(.125,rough**2)),image
        if n.type not in ('BSDF_PRINCIPLED','BSDF_DIFFUSE','BSDF_GLASS','BSDF_GLOSSY'):
            return None
        principled=n.type=='BSDF_PRINCIPLED'
        rgb,image=albedo(n.inputs['Base Color' if principled else 'Color'])
        if n.type=='BSDF_DIFFUSE':
            return coating('diffuse',rgb),image
        if n.type=='BSDF_GLASS' or (principled and scalar(n.inputs['Transmission Weight'])>=.99):
            return coating('glass',rgb,scalar(n.inputs['IOR'])),image
        metal=not principled or scalar(n.inputs['Metallic'])>=.5
        rough=scalar(n.inputs['Roughness'])
        if principled and not metal and scalar(n.inputs['Coat Weight'])>.5:
            rough=scalar(n.inputs['Coat Roughness'])
        return coating('ggx' if metal else 'varnish',rgb,max(.125,min(1,rough**2))),image
    except (ValueError,KeyError,TypeError):
        return None
