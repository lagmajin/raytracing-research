"""Kitchen CPU screening. Counts of work only, not GPU timing."""
from pathlib import Path
import numpy as np
from order_pilots import unit, trimesh, RayMeshIntersector
from dxr_resident import read_pfm

root=Path('out/interiors/kitchen')


def filtering():
    table=read_pfm(root/'TabletopBSDF.pfm')
    height,width=table.shape[:2]
    rng=np.random.default_rng(42)
    # 8x4 contiguous pixels per wave, random subtexel phases.
    y,x=np.mgrid[:4,:8]
    origins=rng.random((512,1,2))*[width,height]
    for scale in (1,2,4,8):
        uv=origins+np.stack([x.ravel(),y.ravel()],axis=1)/scale
        xy=np.floor(uv).astype(int)
        wx,wy=(uv-xy).transpose(2,0,1)
        weights=np.stack([(1-wx)*(1-wy),wx*(1-wy),(1-wx)*wy,wx*wy],axis=2)
        taps=xy[:,:,None,:]+np.array([[0,0],[1,0],[0,1],[1,1]])
        ids=taps[...,0]%width+width*(taps[...,1]%height)
        palette=table.reshape(-1,3)
        charges=[]
        for wave,w in zip(ids,weights):
            distinct,indices=np.unique(wave,return_inverse=True)
            charges.append(len(distinct))
            fetched=palette[distinct][indices.reshape(wave.shape)]
            assert np.array_equal((fetched*w[...,None]).sum(1),(palette[wave]*w[...,None]).sum(1))
        print('magnification, unique/pixel, waves fitting 32',scale,np.mean(charges)/32,np.mean(np.array(charges)<=32))


def shadows():
    meshes=[]
    materials={}
    for record in (root/'kitchen.rt').read_text().splitlines():
        t=record.split()
        if not t:
            continue
        if t[0]=='camera':
            eye,target,up=np.array(t[1:10],float).reshape(3,3)
        if t[0]=='material':
            materials[t[1]]=t[2]
        if t[0]=='obj' and materials[t[1]] not in ('glass','light'):
            assert np.array_equal(np.array(t[3:],float).reshape(3,4),np.eye(3,4))
            meshes.append(trimesh.load_mesh(root/t[2],process=False))
        if t[:2]==['quad','lamp295']:
            a,b,c=np.array(t[2:],float).reshape(3,3)
    scene=trimesh.util.concatenate(meshes)
    rt=RayMeshIntersector(scene)
    forward=unit(target-eye)
    right=unit(np.cross(forward,up))
    y,x=np.mgrid[:45,:80]
    rays=unit(forward+((x.ravel()[:,None]-39.5)*right+
              (22-y.ravel()[:,None])*up)*np.tan(np.pi/6)/40)
    hit,_,_=rt.intersects_location(np.tile(eye,(len(rays),1)),rays,multiple_hits=False)
    start=hit+unit(a+.5*(b+c)-hit)*1e-4
    # A center blocker supplies a shadow cone. Verify all four corners of
    # each light cell in homogeneous coordinates. Unresolved cells stay exact.
    centers,idx,face=rt.intersects_location(start,a+.5*(b+c)-start,multiple_hits=False)
    valid=np.linalg.norm(centers-start[idx],axis=1)<np.linalg.norm(a+.5*(b+c)-start[idx],axis=1)
    idx,face=idx[valid],face[valid]
    o=start[idx]
    p,q,r=scene.triangles[face].transpose(1,0,2)
    u,v=q-p,r-p
    def dot(a,b):
        return (a*b).sum(1)
    def inside(target):
        d=target-o
        h=np.cross(d,v)
        k=np.cross(o-p,u)
        det=dot(u,h)
        sign=np.sign(det)
        D=abs(det)
        U,V,T=sign*dot(o-p,h),sign*dot(d,k),sign*dot(v,k)
        return ((D*D>1e-6*dot(u,u)*dot(v,v)*dot(d,d))&(U>.002*D)&(V>.002*D)&
                (U+V<.998*D)&(T>.001*D)&(T<.999*D))
    for n in (1,2,4,8):
        grid={(i,j):inside(a+b*i/n+c*j/n) for i in range(n+1) for j in range(n+1)}
        saved=0
        for i in range(n):
            for j in range(n):
                mask=grid[i,j]&grid[i+1,j]&grid[i,j+1]&grid[i+1,j+1]
                if not mask.any():
                    continue
                target=a+b*(i+.5)/n+c*(j+.5)/n
                d=target-o[mask]
                hits,which,_=rt.intersects_location(o[mask],d,multiple_hits=False)
                assert len(which)==len(d) and np.all(np.linalg.norm(hits-o[mask][which],axis=1)<np.linalg.norm(d[which],axis=1))
                saved+=len(d)
        print('grid, pilot rays, corner tests, skipped, baseline',n,len(start),len(idx)*(n+1)**2,saved,len(start)*n*n)


if __name__=='__main__':
    filtering()
    shadows()
