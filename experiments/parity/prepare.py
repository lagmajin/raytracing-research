"""Canonical diffuse camera-light scene. Inputs are trusted local geometry exports."""
import sys
from pathlib import Path
import numpy as np

source, folder = map(Path, sys.argv[1:])
folder.mkdir(exist_ok=True, parents=True)

with source.open() as src, (folder/'scene.rt').open('w') as dst:
    print('size 960 540\nmaterial clay diffuse .6 .6 .6\nmaterial panel light 45 45 45', file=dst)
    for line in src:
        if line.startswith('camera '):
            print(line.strip(), file=dst)
            camera = np.fromstring(line[7:], sep=' ')
        elif line.startswith('triangle '):
            print('triangle clay', line.split(' ', 2)[2], end='', file=dst)
        elif line.startswith('obj '):
            _, _, name, *transform = line.split()
            assert list(map(float, transform)) == [1,0,0,0,0,1,0,0,0,0,1,0]
            v, f = [], []
            for row in (source.parent/name).read_text().splitlines():
                if row.startswith('v '):
                    v.append(row.split()[1:4])
                elif row.startswith('f '):
                    ids = [int(x.split('/')[0])-1 for x in row.split()[1:]]
                    assert min(ids)>=0
                    f.extend((ids[0],ids[i],ids[i+1]) for i in range(1,len(ids)-1))
            if f:
                tri = np.array(v, dtype=float)[f]

                tri[:,1:] -= tri[:,:1]
                np.savetxt(dst,tri.reshape(-1,9),fmt='triangle clay '+' '.join(['%.12g']*9))
    eye, target, up = camera[:9].reshape(3,3)
    def unit(v):
        return v/np.linalg.norm(v)
    front = unit(target-eye)
    right = unit(np.cross(front,up))
    up = np.cross(right,front)
    corner = eye-.06*front-.25*up+.25*right
    panel = np.array([corner,-.5*right,.5*up])
    print('quad panel', *panel.flatten().tolist(), file=dst)
with (folder/'scene.rt').open() as f:
    tri = np.loadtxt((x[14:] for x in f if x.startswith('triangle clay ')),dtype=np.float32).reshape(-1,3,3)
tri = tri[np.linalg.norm(np.cross(tri[:,1],tri[:,2]),axis=1)>1e-10]
with (folder/'scene.rt').open('w') as dst:
    print('size 960 540\nmaterial clay diffuse .6 .6 .6\nmaterial panel light 45 45 45', file=dst)
    print('camera',*camera.tolist(),file=dst)
    print('quad panel',*panel.flatten().tolist(),file=dst)
    np.savetxt(dst,tri.reshape(-1,9),fmt='triangle clay '+' '.join(['%.9g']*9))
tri[:,1:] += tri[:,:1]
np.savez(folder/'mesh.npz', camera=camera, panel=panel, tri=tri)
print(folder, len(tri))
