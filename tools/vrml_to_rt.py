#!/usr/bin/env python3
"""Convert a restricted static VRML 2.0 IndexedFaceSet to .rt triangles."""
import argparse
import math
from pathlib import Path
import re
import sys
from ply_to_rt import PlyError, convert, dxr_precision_info, scene_text, shape_lines, write_output

TOKEN=re.compile(r'\s*(?:(#[^\n]*)|([{}\[\],])|([A-Za-z_][A-Za-z_0-9]*)|([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?))')

def load(path):
    with path.open('rb') as f: data=f.read(64*1024*1024+1)
    if len(data)>64*1024*1024: raise PlyError('VRML exceeds 64 MiB')
    try: source=data.decode('utf-8-sig')
    except UnicodeError as e: raise PlyError('invalid UTF-8') from e
    header,sep,source=source.partition('\n')
    if not sep or header.strip()!='#VRML V2.0 utf8': raise PlyError('expected VRML 2.0 utf8 header')
    tokens=[]; at=0
    while at<len(source):
        m=TOKEN.match(source,at)
        if not m:
            if not source[at:].strip(): break
            raise PlyError('unsupported VRML syntax')
        at=m.end()
        if m.group(1) or m.group(2)==',': continue
        tokens.append(m.group(2) or m.group(3) or m.group(4))
        if len(tokens)>2_000_000: raise PlyError('too many VRML tokens')
    i=0
    def take():
        nonlocal i
        if i>=len(tokens): raise PlyError('truncated VRML')
        t=tokens[i]; i+=1; return t
    def expect(value):
        if take()!=value: raise PlyError('expected '+value)
    def number():
        try: v=float(take())
        except ValueError as e: raise PlyError('invalid coordinate') from e
        if not math.isfinite(v): raise PlyError('non-finite coordinate')
        return v
    expect('Shape'); expect('{'); expect('geometry'); expect('IndexedFaceSet'); expect('{')
    expect('coord'); expect('Coordinate'); expect('{'); expect('point'); expect('[')
    vertices=[]
    while i<len(tokens) and tokens[i]!=']':
        vertices.append((number(),number(),number()))
        if len(vertices)>100000: raise PlyError('too many vertices')
    expect(']'); expect('}'); expect('coordIndex'); expect('[')
    faces=[]; current=[]; total=0
    while i<len(tokens) and tokens[i]!=']':
        try: index=int(take())
        except ValueError as e: raise PlyError('invalid coordinate index') from e
        if index==-1:
            if len(current)<3 or len(set(current))!=len(current): raise PlyError('invalid face')
            faces.append(current); current=[]
            if len(faces)>100000: raise PlyError('too many faces')
        else:
            if index<0 or index>=len(vertices): raise PlyError('coordinate index out of range')
            current.append(index); total+=1
            if total>500000: raise PlyError('too many face indices')
    if current: raise PlyError('last face lacks -1 terminator')
    expect(']'); expect('}'); expect('}')
    if i!=len(tokens) or not faces: raise PlyError('unsupported trailing nodes or empty mesh')
    return vertices,faces

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('input',type=Path); p.add_argument('output')
    p.add_argument('--material',default='vrml_mesh'); p.add_argument('--scale',type=float,default=1)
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
        for msg in dxr_precision_info(triangles): print('vrml_to_rt: '+msg,file=sys.stderr)
    except (OSError,PlyError) as e: p.exit(2,f'vrml_to_rt: {e}\n')
    return 0
if __name__=='__main__': raise SystemExit(main())
