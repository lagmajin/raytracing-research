"""Bounded OBJ sampling for the interactive viewport. Never used by the renderer."""
from pathlib import Path
import numpy as np
from PIL import Image
if __package__:
    from .engine import camera, unit
else:
    from engine import camera, unit


def vertices(path, limit):
    points = []
    with path.open('rb') as mesh:
        size = path.stat().st_size
        for pos in range(0,size,max(4096,size//128)):
            mesh.seek(pos)
            if pos: mesh.readline()
            block = mesh.read(4096).splitlines()[:-1]
            for row in block:
                if row.startswith(b'v '):
                    points.append(row.split()[1:4])
    if not points: return None
    return np.array(points[::max(1,len(points)//limit)][:limit],float)


def proxy(path):
    lines = [line.split('#')[0].split() for line in path.read_text(encoding='utf-8-sig').splitlines()]
    cam = next((r for r in lines if r[:1]==['camera']),None)
    if not cam: return None
    count = sum(r[:1]==['obj'] for r in lines)
    parts = []
    grid = np.linspace(0,1,32)
    u,v = np.meshgrid(grid,grid)
    for r in lines:
        if not r: continue
        if r[0]=='obj':
            points = vertices(path.parent/r[2],max(64,32000//count))
            if points is None: continue
            if len(r)==15:
                m = np.array(r[3:],float).reshape(3,4)
                points = points@m[:,:3].T+m[:,3]
            parts.append(points)
        elif r[0] in ('quad','triangle'):
            origin,a,b = np.array(r[2:11],float).reshape(3,3)
            surface = origin+u[:,:,None]*a+v[:,:,None]*b
            parts.append(surface[u+v<=1] if r[0]=='triangle' else surface.reshape(-1,3))
        elif r[0]=='sphere':
            p = np.array(r[2:5],float)
            a,b = 2*np.pi*u,np.pi*v
            parts.append(p+float(r[5])*np.stack([np.cos(a)*np.sin(b),np.sin(a)*np.sin(b),np.cos(b)],2).reshape(-1,3))
        if len(parts)>=2048: break
    if not parts: return None
    pts = np.concatenate(parts)
    return cam,pts[::max(1,len(pts)//60000)]


def project(data,orbit,w,h):
    row,points = data
    cam = camera(row,orbit)
    eye,target,up = (np.fromstring(v,sep=' ') for v in cam[1:4])
    z = unit(target-eye)
    x = unit(np.cross(z,up))
    xyz = (points-eye)@np.array([x,np.cross(x,z),z]).T
    xyz = xyz[xyz[:,2]>1e-6]
    xy = xyz[:,:2]/xyz[:,2:]*[1,-1]*w/(2*np.tan(np.radians(float(row[10])/2)))+[w/2,h/2]
    ok = (xy[:,0]>=0)&(xy[:,1]>=0)&(xy[:,0]<w-1)&(xy[:,1]<h-1)
    x,y = xy[ok].astype(int).T
    img = np.full((h,w,3),[16,20,25],np.uint8)
    tint = (0.25+0.75/(1+xyz[ok,2:]/max(1e-6,np.linalg.norm(target-eye))))*[150,225,255]
    img[y,x] = img[y+1,x] = img[y,x+1] = tint
    return Image.fromarray(img)
