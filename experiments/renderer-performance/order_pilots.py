"""CPU feasibility tests, not GPU timings. Requires numpy, trimesh, embreex."""
from pathlib import Path
import numpy as np
import trimesh
from trimesh.ray.ray_pyembree import RayMeshIntersector


def unit(x):
    return x/np.linalg.norm(x, axis=-1, keepdims=True)


def kitchen():
    root = Path('out/interiors/kitchen')
    meshes, lamps, kinds = [], [], {}
    for line in (root/'kitchen.rt').read_text().splitlines():
        t = line.split()
        if not t:
            continue
        if t[0]=='material':
            kinds[t[1]]=t[2]
        if t[0]=='camera':
            eye, target, up = np.array(t[1:10],float).reshape(3,3)
        if t[0]=='obj' and kinds[t[1]] not in ('glass','light'):
            assert np.array_equal(np.array(t[3:],float).reshape(3,4),np.eye(3,4))
            meshes.append(trimesh.load_mesh(root/t[2],process=False))
        if t[0]=='quad' and kinds[t[1]]=='light':
            a,b,c=np.array(t[2:],float).reshape(3,3)
            lamps.append(a+.5*(b+c))
    scene=trimesh.util.concatenate(meshes)
    rt=RayMeshIntersector(scene)
    forward=unit(target-eye)
    right=unit(np.cross(forward,up))
    y,x=np.mgrid[:90,:160]
    rays=unit(forward+((x.ravel()[:,None]-79.5)*right+
              (44.5-y.ravel()[:,None])*up)*np.tan(np.pi/6)/80)
    hit,ids,faces=rt.intersects_location(np.tile(eye,(len(rays),1)),rays,multiple_hits=False)
    order=np.argsort(ids)
    hit,ids,faces=hit[order],ids[order],faces[order]
    d=rays[ids]
    n=scene.face_normals[faces]
    refl=d-2*(d*n).sum(1)[:,None]*n
    # Application-level cut of eight octants. Test segment vs all child boxes.
    lo,hi=scene.bounds
    mid=(lo+hi)*.5
    inv=1/np.where(refl==0,1e-20,refl)
    code=np.zeros(len(hit),np.uint32)
    for i in range(8):
        high=(i & np.array([1,2,4]))!=0
        a=(np.where(high,mid,lo)-hit)*inv
        b=(np.where(high,hi,mid)-hit)*inv
        code|=((np.maximum(0,np.minimum(a,b).max(1))<=np.minimum(1,np.maximum(a,b).min(1))).astype(np.uint32)<<i)
    dest=rt.intersects_first(hit+1e-4*refl,refl)
    obj=np.repeat(np.arange(len(meshes)),[len(m.faces) for m in meshes])
    label=np.where(dest<0,-1,obj[dest])
    tile=(ids//160//8)*20+(ids%160)//8
    for name,key in [('pixel',ids),('cut',code)]:
        idx=np.lexsort((key,tile))
        adj=np.diff(tile[idx])==0
        print(name,'equal code, equal reflected object including misses',
              np.mean(np.diff(code[idx])[adj]==0),np.mean(np.diff(label[idx])[adj]==0))
    # Train first-blocker mesh priority on even pixels, evaluate on odd.
    seg=np.array(lamps)[(ids//160)%len(lamps)]-hit
    v=unit(seg)
    p=hit+v*1e-4
    q,j,f=rt.intersects_location(p,v,multiple_hits=False)
    blocked=np.full(len(p),-1)
    ok=np.linalg.norm(q-p[j],axis=1)<np.linalg.norm(seg[j],axis=1)-2e-4
    blocked[j[ok]]=obj[f[ok]]
    train=(ids%2==0)&(blocked>=0)
    freq=np.bincount(blocked[train],minlength=len(meshes))
    test=ids%2==1
    for name,priority in [('file',np.arange(len(meshes))),('trained',np.argsort(-freq))]:
        pending=np.flatnonzero(test)
        checks=0
        for k in priority[:4]:
            checks+=len(pending)
            q,j,_=RayMeshIntersector(meshes[k]).intersects_location(p[pending],v[pending],multiple_hits=False)
            ok=np.linalg.norm(q-p[pending[j]],axis=1)<np.linalg.norm(seg[pending[j]],axis=1)-2e-4
            assert np.all(blocked[pending[j[ok]]]>=0)
            pending=np.delete(pending,j[ok])
        print(name,'candidate tests, fallback rays, total',checks,len(pending),test.sum())


def materials():
    # Isotropic GGX, separable Smith, F=1. Integrate over solid angle.
    mu=(np.arange(128)+.5)/128
    phi=(np.arange(256)+.5)*np.pi/128
    x=np.sqrt(1-mu[:,None]**2)*np.cos(phi)
    for alpha in (.125,.5):
        def g(c):
            return 2*c/(c+np.sqrt(alpha**2+(1-alpha**2)*c*c))
        def energy(v):
            h2=(v+mu[:,None])**2/(2+2*(v*mu[:,None]+np.sqrt(1-v*v)*x))
            return np.mean(alpha**2/(1+(alpha**2-1)*h2)**2*g(v)*g(mu[:,None])/(2*v))
        a,b=energy(.25),energy(.95)
        print('alpha, furnace before, reciprocal factor ratio',alpha,a,b,b/a)
    # Independent rank-4 angular fit, no assumption that RGB F0 identifies n,k.
    def fresnel(n,k):
        c=mu[:,None]
        z=n+1j*k
        t=np.sqrt(z*z-1+c*c)
        return .5*(abs((c-t)/(c+t))**2+abs((z*z*c-t)/(z*z*c+t))**2)
    n,k=np.meshgrid(np.linspace(.1,3,12),np.linspace(.5,6,16))
    basis=np.linalg.svd(fresnel(n.ravel(),k.ravel()),full_matrices=False)[0][:,:4]
    eta,ext=np.array([.22,1.3,2.6]),np.array([3.2,2.7,4.2])
    f=fresnel(eta,ext)
    f0=((eta-1)**2+ext**2)/((eta+1)**2+ext**2)
    for model in (f0+(1-f0)*(1-mu[:,None])**5,basis@(basis.T@f)):
        print('angular RMSE, range',np.sqrt(np.mean((model-f)**2)),model.min(),model.max())


if __name__=='__main__':
    kitchen()
    materials()
