"""Validate MaterialX via the official SDK and lower selected OpenPBR endpoints."""
import argparse
import math
import struct
import hashlib
import os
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
    maps={}
    baked={}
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
            if key not in ('base_color','base_metalness','specular_roughness','specular_weight','coat_weight','coat_roughness','coat_ior',
                           'fuzz_weight','fuzz_roughness','transmission_weight','transmission_color','specular_ior'):
                raise ValueError('unsupported OpenPBR input '+key)
            if p.getActiveColorSpace():
                raise ValueError('expected linear data without color transforms')
            src=p.getConnectedNode()
            if src and key=='base_color' and src.getCategory() in ('image','ramplr'):
                if src.getActiveColorSpace() or any(q.getActiveColorSpace() or not q.hasValueString() for q in src.getInputs()):
                    raise ValueError('expected linear literal texture inputs')
                keys={q.getName() for q in src.getInputs()}
                if src.getCategory()=='image':
                    if keys!={'file'} or src.getActiveFilePrefix():
                        raise ValueError('only a relative linear PFM file is supported')
                    path=(document.parent/src.getInput('file').getValueString()).resolve()
                    if path.suffix.lower()!='.pfm' or not path.is_file():
                        raise ValueError('missing linear PFM image')
                else:
                    if keys!={'valuel','valuer'}:
                        raise ValueError('ramplr requires two literal colors and default UV')
                    a,b=[src.getInput(k).getValue() for k in ('valuel','valuer')]
                    if not all(math.isfinite(x) and 0<=x<=1 for x in [*a,*b]):
                        raise ValueError('invalid ramp colors')
                    row=b''.join(struct.pack('<3f',*(x+(y-x)*(i+.5)/256 for x,y in zip(a,b))) for i in range(256))
                    path=output.parent/('ramp-'+hashlib.sha256(row).hexdigest()[:16]+'.pfm')
                    baked[path]=b'PF\n256 2\n-1.0\n'+row*2
                maps[name]=Path(os.path.relpath(path,output.parent)).as_posix()
                if any(c.isspace() or c=='#' for c in maps[name]):
                    raise ValueError('unsupported image path')
                values[key]=(1.,1.,1.)
                continue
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
        coat,fuzz,glass=[float(val(k)) for k in ('coat_weight','fuzz_weight','transmission_weight')]
        if any(w not in (0,1) for w in (coat,fuzz,glass)) or coat+fuzz+glass>1:
            raise ValueError('only one full strength layer supported')
        allowed={'base_color','base_metalness','specular_weight','specular_roughness'}
        if coat:
            allowed.update(('coat_weight','coat_roughness','coat_ior'))
        if fuzz:
            allowed.update(('fuzz_weight','fuzz_roughness'))
        if glass:
            allowed.update(('transmission_weight','transmission_color','specular_ior'))
        if values.keys()-allowed:
            raise ValueError('unused or unsupported layer inputs for '+name)
        if glass and metal==0 and spec==1 and rough==0 and name not in maps:
            ior=float(val('specular_ior'))
            tint=list(val('transmission_color'))
            if not math.isfinite(ior) or ior<=1 or not all(0<=x<=1 for x in tint):
                raise ValueError('invalid dielectric')
            payload='glass '+' '.join(map(str,[*tint,ior]))
        elif (coat or fuzz) and metal==0 and spec==0:
            roughness=float(val('coat_roughness' if coat else 'fuzz_roughness'))
            if not 0<=roughness<=1:
                raise ValueError('invalid layer roughness')
            width=roughness**2
            if not .125<=width<=1 or (coat and val('coat_ior')!=1.5):
                raise ValueError('layer requires alpha >= .125 and coat IOR 1.5')
            payload=('varnish' if coat else 'fabric')+f' {color} {width}'
        elif coat or fuzz or glass:
            raise ValueError('unsupported base and layer combination')
        elif metal==1 and spec==1 and rough*rough>=.125-1e-7:
            payload=f'openpbr_metal {color} {max(.125,rough*rough)}'
        elif metal==0 and spec==0:
            payload=f'diffuse {color}'
        else:
            raise ValueError('expected pure metal (alpha >= .125) or specular-free diffuse: '+name)
        replacements[name]=f'material {name} {payload}'
    lines=scene.read_text(encoding='utf8').splitlines()
    names=set(replacements)
    lines=[line for line in lines if not (len(line.split())>=3 and line.split()[0]=='albedo-map' and line.split()[1] in maps)]
    for i,line in enumerate(lines):
        w=line.split()
        if len(w)>=2 and w[0]=='material' and w[1] in names:
            lines[i]=replacements.pop(w[1])
            if w[1] in maps:
                lines[i]+=f'\nalbedo-map {w[1]} {maps[w[1]]}'
    if replacements:
        raise ValueError('unmatched materials '+str(list(replacements)))
    for path,data in baked.items():
        if path.exists() and path.read_bytes()!=data:
            raise ValueError('refusing to replace existing texture')
        if not path.exists():
            path.write_bytes(data)
    output.write_text('\n'.join(lines)+'\n',encoding='utf8')
    print('MaterialX',mx.__version__,'lowered',len(names),'materials')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['document','scene','output']:
        p.add_argument(key,type=Path)
    convert(**vars(p.parse_args()))
