#!/usr/bin/env python3
"""Convert ASCII OFF, COFF and NOFF meshes to .rt or OBJ."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, dxr_precision_info, obj_text, scene_text, shape_lines, write_output

def load_off(path):
    with Path(path).open('rb') as stream:
        data = stream.read(64*1024*1024+1)
    if len(data)>64*1024*1024: raise PlyError('OFF exceeds 64 MiB')
    try: text=data.decode('ascii')
    except UnicodeDecodeError as e: raise PlyError('only ASCII OFF is supported') from e
    lines=[s for line in text.splitlines() if (s:=line.split('#',1)[0].split())]
    if not lines or lines[0][0] not in ('OFF','COFF','NOFF'): raise PlyError('expected OFF, COFF or NOFF')
    kind=lines[0][0]
    counts=lines[0][1:] if len(lines[0])>1 else lines[1] if len(lines)>1 else []
    rows=lines[1:] if len(lines[0])>1 else lines[2:]
    try:
        if len(counts)!=3: raise PlyError('expected three counts')
        nv,nf,ne=map(int,counts)
        if not (0<nv<=100000 and 0<nf<=100000 and 0<=ne<=500000 and len(rows)==nv+nf): raise PlyError('invalid counts or record count')
        vertices=[]; normals=[]; polygons=[]; colored=kind=='COFF'; total=0
        def color(vals):
            if len(vals) not in (3,4): raise PlyError('expected RGB or RGBA')
            x=list(map(float,vals))
            if not all(math.isfinite(y) for y in x) or not (all(0<=y<=1 for y in x) or all(re.fullmatch(r'[+]?[0-9]+',s) and 0<=y<=255 for s,y in zip(vals,x))): raise PlyError('invalid color')
        for row in rows[:nv]:
            if len(row) not in ((6,) if kind=='NOFF' else (6,7) if kind=='COFF' else (3,)): raise PlyError('invalid vertex record')
            v=tuple(map(float,row[:3]))
            if not all(math.isfinite(x) for x in v): raise PlyError('non-finite vertex')
            vertices.append(v)
            if kind=='COFF': color(row[3:])
            if kind=='NOFF':
                n=tuple(map(float,row[3:])); length=math.hypot(*n)
                if not math.isfinite(length) or length==0: raise PlyError('invalid normal')
                normals.append(tuple(x/length for x in n))
        for row in rows[nv:]:
            count=int(row[0]); total+=count
            if count<3 or total>500000 or len(row)<count+1: raise PlyError('invalid face')
            face=list(map(int,row[1:count+1]))
            if any(i<0 or i>=nv for i in face): raise PlyError('face index out of range')
            if len(row)>count+1: color(row[count+1:]); colored=True
            polygons.append(face)
        return vertices,polygons,normals,colored
    except (ValueError, IndexError) as e:
        raise PlyError('invalid OFF data: '+str(e)) from e

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('input'); p.add_argument('output'); p.add_argument('--format',choices=('rt','obj'),default='rt'); p.add_argument('--material',default='off_mesh'); p.add_argument('--color',nargs=3,type=float,default=(.68,.72,.78)); p.add_argument('--scale',type=float,default=1.); p.add_argument('--translate',nargs=3,type=float,default=(0.,0.,0.)); p.add_argument('--size',nargs=2,type=int,default=(640,400)); p.add_argument('--shapes-only',action='store_true'); p.add_argument('--force',action='store_true'); a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*',a.material): p.error('invalid material')
    if not math.isfinite(a.scale) or a.scale<=0 or not all(math.isfinite(x) for x in (*a.color,*a.translate)) or any(x<0 or x>1 for x in a.color) or any(x<1 or x>16384 for x in a.size): p.error('invalid scale, color, translation or size')
    if a.format=='obj' and a.shapes_only or a.output=='-' and a.force: p.error('incompatible options')
    source=Path(a.input).resolve(); output=Path(a.output).resolve() if a.output!='-' else None
    if output==source: p.error('output must not overwrite input')
    try:
        vertices,faces,normals,colored=load_off(source); triangles=convert(vertices,faces,a.material,a.scale,a.translate)
        if a.format=='obj':
            attrs={'normal_names':('nx','ny','nz') if normals else (), 'normals':normals,'uv_names':(),'face_uv_name':None,'uvs':[],'face_uvs':[]}
            content=obj_text(vertices,faces,attrs,a.scale,a.translate).replace('# Converted from PLY;','# Converted from OFF;',1)
        else: content='\n'.join(shape_lines(triangles,a.material))+'\n' if a.shapes_only else scene_text(triangles,a.material,a.color,*a.size)
        if output is None: sys.stdout.write(content)
        else: write_output(output,content,a.force)
        if colored: print('off_to_rt: info: vertex/face colors are not preserved',file=sys.stderr)
        if normals and a.format=='rt': print('off_to_rt: info: vertex normals are not preserved in .rt; use --format obj',file=sys.stderr)
        for info in dxr_precision_info(triangles): print('off_to_rt: info: '+info,file=sys.stderr)
    except (OSError,PlyError) as e: print('off_to_rt: '+str(e),file=sys.stderr); return 2
    return 0
if __name__=='__main__': raise SystemExit(main())
