#!/usr/bin/env python3
"""Convert ASCII DXF 3DFACE entities into .rt triangles."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, dxr_precision_info, scene_text, shape_lines, write_output

def load(path):
    with path.open('rb') as f: data=f.read(64*1024*1024+1)
    if len(data)>64*1024*1024: raise PlyError('DXF exceeds 64 MiB')
    try: lines=data.decode('ascii').splitlines()
    except UnicodeError as e: raise PlyError('only ASCII DXF is supported') from e
    if len(lines)%2: raise PlyError('truncated DXF group pair')
    pairs=[]
    for i in range(0,len(lines),2):
        try: code=int(lines[i].strip())
        except ValueError as e: raise PlyError('invalid DXF group code') from e
        pairs.append((code,lines[i+1].strip()))
    vertices=[]; faces=[]; section=None; saw_eof=False; i=0
    while i<len(pairs):
        code,value=pairs[i]; i+=1
        if code!=0:
            if section is not None and section != 'ENTITIES': continue
            raise PlyError('expected DXF entity or section marker')
        kind=value.upper()
        if kind=='SECTION':
            if section is not None or i>=len(pairs) or pairs[i][0]!=2: raise PlyError('invalid SECTION')
            section=pairs[i][1].upper(); i+=1; continue
        if kind=='ENDSEC':
            if section is None: raise PlyError('unexpected ENDSEC')
            section=None; continue
        if kind=='EOF':
            if section is not None or i!=len(pairs): raise PlyError('invalid EOF')
            saw_eof=True; break
        fields=[]
        while i<len(pairs) and pairs[i][0]!=0: fields.append(pairs[i]); i+=1
        if section!='ENTITIES': continue
        if kind!='3DFACE': raise PlyError('unsupported DXF entity in ENTITIES: '+kind)
        coords={}
        for group,value in fields:
            if group in (10,20,30,11,21,31,12,22,32,13,23,33):
                if group in coords: raise PlyError('duplicate 3DFACE coordinate')
                try: coords[group]=float(value)
                except ValueError as e: raise PlyError('invalid 3DFACE coordinate') from e
                if not math.isfinite(coords[group]): raise PlyError('non-finite 3DFACE coordinate')
        points=[]
        for k in range(4):
            if k==3 and not any(x in coords for x in (13,23,33)): break
            if not all(x in coords for x in (10+k,20+k,30+k)): raise PlyError('incomplete 3DFACE vertex')
            points.append(tuple(coords[x+k] for x in (10,20,30)))
        if len(points)==4 and points[3]==points[2]: points.pop()
        if len(points)<3: raise PlyError('3DFACE needs three vertices')
        if len(faces)>=100000: raise PlyError('too many faces')
        faces.append(tuple(range(len(vertices),len(vertices)+len(points)))); vertices.extend(points)
    if not saw_eof or not faces: raise PlyError('missing EOF or no 3DFACE entities')
    return vertices,faces

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('input',type=Path); p.add_argument('output')
    p.add_argument('--material',default='dxf_mesh'); p.add_argument('--scale',type=float,default=1)
    p.add_argument('--translate',type=float,nargs=3,default=(0,0,0)); p.add_argument('--size',type=int,nargs=2,default=(640,400))
    p.add_argument('--color',type=float,nargs=3,default=(.68,.72,.78)); p.add_argument('--shapes-only',action='store_true'); p.add_argument('--force',action='store_true'); a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]*',a.material): p.error('invalid material')
    if not math.isfinite(a.scale) or a.scale<=0 or not all(math.isfinite(x) for x in (*a.translate,*a.color)) or any(x<0 or x>1 for x in a.color) or any(x<1 or x>16384 for x in a.size): p.error('invalid numeric option')
    dest=Path(a.output).resolve() if a.output!='-' else None
    if dest==a.input.resolve() or (dest is None and a.force): p.error('invalid output')
    try:
        vertices,faces=load(a.input); triangles=convert(vertices,faces,a.material,a.scale,a.translate)
        result='\n'.join(shape_lines(triangles,a.material))+'\n' if a.shapes_only else scene_text(triangles,a.material,a.color,*a.size)
        if dest is None: sys.stdout.write(result)
        else: write_output(dest,result,a.force)
        for msg in dxr_precision_info(triangles): print('dxf_to_rt: '+msg,file=sys.stderr)
    except (OSError,PlyError) as e: p.exit(2,f'dxf_to_rt: {e}\n')
    return 0
if __name__=='__main__': raise SystemExit(main())
