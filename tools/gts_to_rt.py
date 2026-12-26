#!/usr/bin/env python3
"""Convert a plain ASCII GTS triangulated surface to .rt triangles."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, dxr_precision_info, scene_text, shape_lines, write_output

def load(path):
    with path.open('rb') as stream: data=stream.read(64*1024*1024+1)
    if len(data)>64*1024*1024: raise PlyError('GTS exceeds 64 MiB')
    try: rows=[s for row in data.decode('ascii').splitlines() if (s:=row.split('#',1)[0].split())]
    except UnicodeError as e: raise PlyError('GTS must be ASCII') from e
    if not rows or len(rows[0])!=3: raise PlyError('expected three GTS counts')
    try: nv,ne,nf=map(int,rows[0])
    except ValueError as e: raise PlyError('invalid GTS counts') from e
    if not (0<nv<=100000 and 0<ne<=300000 and 0<nf<=100000) or len(rows)!=1+nv+ne+nf: raise PlyError('invalid GTS counts or length')
    vertices=[]
    for row in rows[1:1+nv]:
        if len(row)!=3: raise PlyError('expected three vertex coordinates')
        try: point=tuple(map(float,row))
        except ValueError as e: raise PlyError('invalid vertex') from e
        if not all(map(math.isfinite,point)): raise PlyError('non-finite vertex')
        vertices.append(point)
    edges=[]
    for row in rows[1+nv:1+nv+ne]:
        if len(row)!=2: raise PlyError('expected two edge indices')
        try: edge=tuple(int(x)-1 for x in row)
        except ValueError as e: raise PlyError('invalid edge') from e
        if any(v<0 or v>=nv for v in edge) or edge[0]==edge[1]: raise PlyError('invalid edge indices')
        edges.append(edge)
    faces=[]
    for row in rows[1+nv+ne:]:
        if len(row)!=3: raise PlyError('expected three face edges')
        try: ids=[int(x)-1 for x in row]
        except ValueError as e: raise PlyError('invalid face') from e
        if len(set(ids))!=3 or any(i<0 or i>=ne for i in ids): raise PlyError('invalid face edge indices')
        a,b,c=(edges[i] for i in ids)
        shared=set(a)&set(b)
        if len(shared)!=1: raise PlyError('face edges do not form a triangle')
        middle=next(iter(shared)); first=next(v for v in a if v!=middle); last=next(v for v in b if v!=middle)
        if first==last or set(c)!={first,last}: raise PlyError('face edges do not close')
        faces.append((first,middle,last))
    return vertices,faces

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('input',type=Path); p.add_argument('output')
    p.add_argument('--material',default='gts_mesh'); p.add_argument('--scale',type=float,default=1)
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
        for msg in dxr_precision_info(triangles): print('gts_to_rt: '+msg,file=sys.stderr)
    except (OSError,PlyError) as e: p.exit(2,f'gts_to_rt: {e}\n')
    return 0
if __name__=='__main__': raise SystemExit(main())
