"""Offline adapter for the three trusted exports. No original assets are bundled."""
from pathlib import Path
from collections import defaultdict
import json
import numpy as np

ROOT = Path('out/authored')
INPUTS = {'kitchen':Path('out/interiors/kitchen/kitchen.rt'),
          'classroom':Path('out/classroom/fixture.rt'),
          'junkshop':Path('out/interiors/studio/normal.rt')}


def pack(name):
    src = INPUTS[name]
    groups = defaultdict(list)
    uvs = defaultdict(list)
    mats, maps, panels, points = {}, {}, [], []
    with src.open() as f:
        for line in f:
            if not line.strip():
                continue
            op,key,*a = line.split()
            if op == 'camera':
                cam = [float(v) for v in [key]+a]
            elif op == 'material':
                mats[key] = a
            elif op == 'albedo-map':
                maps[key] = str(src.parent/a[0])
            elif op == 'triangle':
                groups[key].append(' '.join(a))
            elif op == 'quad' and key not in ('testLight','hall'):
                panels.append([key,list(map(float,a))])
            elif op == 'obj':
                obj = src.parent/a[0]
                if name == 'kitchen':
                    v, t, faces, tex = [], [], [], []
                    for row in obj.read_text().splitlines():
                        if row.startswith('v '):
                            v.append(row.split()[1:4])
                        elif row.startswith('vt '):
                            t.append(row.split()[1:3])
                        elif row.startswith('f '):
                            ids = [s.split('/') for s in row.split()[1:]]
                            for i in range(1,len(ids)-1):
                                corners = [ids[0],ids[i],ids[i+1]]
                                faces.extend(int(c[0])-1 for c in corners)
                                if key in maps:
                                    tex.extend(int(c[1])-1 for c in corners)
                    if faces:
                        groups[key].append(np.asarray(v,'f')[faces])
                        if tex:
                            uvs[key].append(np.asarray(t,'f')[tex])
                else:
                    # Exporter writes de-indexed v/vt triplets with sequential faces.
                    with obj.open() as data:
                        for row in data:
                            if row.startswith('usemtl '):
                                key = row.split()[1]
                            elif row.startswith('v '):
                                groups[key].append(row[2:])
                            elif row.startswith('vt '):
                                uvs[key].append(row[3:])
    if name == 'classroom':
        for row in src.with_suffix('.nodes').read_text().splitlines():
            if row.startswith('point_radial '):
                a = list(map(float,row.split()[2:]))
                points.append(a[:3]+a[-3:])
    if name == 'junkshop':
        rows = src.with_suffix('.wfl').read_text().splitlines()
        for i,row in enumerate(rows[1:]):
            a = np.fromstring(row,sep=' ')
            if a[3]:
                points.append(a[:3].tolist()+a[12:15].tolist())
            else:
                u,v = a[4:7],a[8:11]
                key = f'area{i}'
                mats[key] = ['light']+a[12:15].tolist()
                panels.append([key,np.concatenate([a[:3]-(u+v)/2,u,v]).tolist()])
    arrays = {}
    for key, rows in groups.items():
        if name == 'kitchen':
            verts = np.vstack(rows)
        else:
            verts = np.fromstring(' '.join(rows),dtype='f',sep=' ').reshape(-1,3)
            if len(rows[0].split()) == 9:
                tri = verts.reshape(-1,3,3)
                tri[:,1:] += tri[:,:1]
        assert len(verts)%3==0
        arrays[key] = verts
        if key in uvs:
            uv = np.vstack(uvs[key]) if name=='kitchen' else np.fromstring(' '.join(uvs[key]),dtype='f',sep=' ').reshape(-1,2)
            assert len(uv)==len(verts)
            arrays['uv_'+key] = uv
    meta = dict(cam=cam,materials=mats,maps=maps,panels=panels,points=points,keys=list(groups))
    (ROOT/f'{name}-bridge.json').write_text(json.dumps(meta))
    np.savez(ROOT/f'{name}-bridge.npz',**arrays)
    print(name,len(groups),sum(len(a) for a in arrays.values() if a.shape[1]==3)//3,flush=True)


if __name__ == '__main__':
    import sys
    ROOT.mkdir(exist_ok=True,parents=True)
    for name in sys.argv[1:] or INPUTS:
        pack(name)
