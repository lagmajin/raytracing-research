#!/usr/bin/env python3
"""Convert ASCII VTK legacy POLYDATA polygon meshes to .rt scenes."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, dxr_precision_info, scene_text, shape_lines, write_output

def load(path):
    with path.open('rb') as f: data=f.read(64*1024*1024+1)
    if len(data)>64*1024*1024: raise PlyError('file exceeds 64 MiB')
    try: lines=data.decode('ascii').splitlines()
    except UnicodeError as e: raise PlyError('VTK input must be ASCII') from e
    if len(lines)<5 or not re.fullmatch(r'# vtk DataFile Version \d+\.\d+',lines[0].strip(),re.I): raise PlyError('invalid VTK legacy header')
    if lines[2].strip().upper()!='ASCII' or lines[3].strip().upper()!='DATASET POLYDATA': raise PlyError('only ASCII DATASET POLYDATA is supported')
    tokens=' '.join(lines[4:]).split(); cursor=0
    def take():
        nonlocal cursor
        if cursor>=len(tokens): raise PlyError('truncated VTK data')
        s=tokens[cursor]; cursor+=1; return s
    def integer():
        try: return int(take())
        except ValueError as e: raise PlyError('invalid integer') from e
    if take().upper()!='POINTS': raise PlyError('expected POINTS')
    n=integer(); kind=take().lower()
    if n<1 or n>100000 or kind not in ('float','double'): raise PlyError('invalid POINTS count or type')
    vertices=[]
    for _ in range(n):
        try: p=tuple(float(take()) for _ in range(3))
        except ValueError as e: raise PlyError('invalid coordinate') from e
        if not all(map(math.isfinite,p)): raise PlyError('non-finite coordinate')
        vertices.append(p)
    if take().upper()!='POLYGONS': raise PlyError('expected POLYGONS; attributes and other cell types are unsupported')
    nf=integer(); size=integer()
    if nf<1 or nf>100000 or size<4*nf or size>600000: raise PlyError('invalid polygon counts')
    faces=[]; used=0
    for _ in range(nf):
        count=integer(); used+=count+1
        if count<3 or used>size: raise PlyError('invalid polygon size')
        face=[integer() for _ in range(count)]
        if any(i<0 or i>=n for i in face) or len(set(face))!=count: raise PlyError('invalid polygon indices')
        faces.append(face)
    if used!=size or cursor!=len(tokens): raise PlyError('polygon size mismatch or unsupported trailing attributes')
    return vertices,faces

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('input',type=Path); p.add_argument('output')
    p.add_argument('--material',default='vtk_mesh'); p.add_argument('--scale',type=float,default=1)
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
        for msg in dxr_precision_info(triangles): print('vtk_to_rt: '+msg,file=sys.stderr)
    except (OSError,PlyError) as e: p.exit(2,f'vtk_to_rt: {e}\n')
    return 0
if __name__=='__main__': raise SystemExit(main())
