"""Validate MaterialX via the official SDK and lower selected OpenPBR endpoints."""
import argparse
import math
from pathlib import Path
import MaterialX as mx


def convert(document, scene, output):
    if output.parent.resolve()!=scene.parent.resolve() or output.resolve() in (scene.resolve(),document.resolve()):
        raise ValueError('use a distinct output beside the source scene for relative assets')
    lib=mx.createDocument()
    mx.loadLibraries(mx.getDefaultDataLibraryFolders(),mx.getDefaultDataSearchPath(),lib)
    doc=mx.createDocument()
    mx.readFromXmlFile(doc,str(document))
    mats=list(doc.getMaterialNodes())
    doc.importLibrary(lib)
    ok,why=doc.validate()
    if not ok:
        raise ValueError(why)
    if not mats:
        raise ValueError('expected named surfacematerial nodes')
    replacements={}
    for mat in mats:
        name=mat.getName()
        if mat.getCategory()!='surfacematerial' or [p.getName() for p in mat.getInputs()]!=['surfaceshader']:
            raise ValueError('only a surface shader connection is supported')
        node=mat.getInput('surfaceshader').getConnectedNode()
        if not node or node.getCategory()!='open_pbr_surface' or not node.getNodeDef():
            raise ValueError('expected open_pbr_surface for '+name)
        values={}
        for p in node.getInputs():
            key=p.getName()
            if key not in ('base_color','base_metalness','specular_roughness','specular_weight'):
                raise ValueError('unsupported OpenPBR input '+key)
            if p.getActiveColorSpace():
                raise ValueError('expected linear data without color transforms')
            src=p.getConnectedNode()
            if src:
                if src.getCategory()!='constant':
                    raise ValueError('expected a constant at '+key)
                p=src.getInput('value')
            if not p or not p.hasValueString() or p.getActiveColorSpace():
                raise ValueError('expected a linear literal at '+key)
            values[key]=p.getValue()
        def val(key):
            return values[key] if key in values else node.getNodeDef().getInput(key).getValue()
        rgb=[float(x) for x in val('base_color')]
        metal,rough,spec=[float(val(k)) for k in ('base_metalness','specular_roughness','specular_weight')]
        if not all(math.isfinite(x) and 0<=x<=1 for x in rgb+[metal,rough,spec]):
            raise ValueError('out of range '+name)
        color=' '.join(map(str,rgb))
        if metal==1 and spec==1 and rough*rough>=.125-1e-7:
            payload=f'openpbr_metal {color} {max(.125,rough*rough)}'
        elif metal==0 and spec==0:
            payload=f'diffuse {color}'
        else:
            raise ValueError('expected pure metal (alpha >= .125) or specular-free diffuse: '+name)
        replacements[name]=f'material {name} {payload}'
    lines=scene.read_text(encoding='utf8').splitlines()
    names=set(replacements)
    for i,line in enumerate(lines):
        w=line.split()
        if len(w)>=2 and w[0]=='material' and w[1] in names:
            lines[i]=replacements.pop(w[1])
    if replacements:
        raise ValueError('unmatched materials '+str(list(replacements)))
    output.write_text('\n'.join(lines)+'\n',encoding='utf8')
    print('MaterialX',mx.__version__,'lowered',len(names),'materials')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['document','scene','output']:
        p.add_argument(key,type=Path)
    convert(**vars(p.parse_args()))
