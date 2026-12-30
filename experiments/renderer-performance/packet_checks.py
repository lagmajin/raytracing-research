"""Check coverage of NILE grid prefixes, and the footprint sharing limit."""
import numpy as np
from dxr_resident import read_pfm
from pathlib import Path


def grid(i):
    x=y=0
    for j in range(16):
        y=(y<<1)|((i>>(2*j))&1)
        x=(x<<1)|((i>>(2*j+1))&1)
    return x^y,y


def coverage():
    for depth in range(1,7):
        n=4**depth
        for start in (0,n,2*n):
            cells={(x>>(16-depth),y>>(16-depth)) for x,y in map(grid,range(start,start+n))}
            assert len(cells)==n
    for i in range(0,4096,2):
        assert all(a^b==32768 for a,b in zip(grid(i),grid(i+1)))


def taps():
    table=read_pfm(Path('out/interiors/kitchen/TabletopBSDF.pfm'))
    size=np.array(table.shape[1::-1])
    rng=np.random.default_rng(42)
    origin=rng.uniform(-1,2,(512,1,2))
    xy=np.stack(np.unravel_index(np.arange(32),(4,8))[::-1],axis=1)
    for scale in (1,2,4,8):
        texel=(origin+xy/(size*scale))%1*size-.5
        lower=np.floor(texel).astype(int)
        taps=(lower[:,:,None,:]+[[0,0],[1,0],[0,1],[1,1]])%size
        peer=np.arange(32)^1
        share=np.all(taps==taps[:,peer],axis=(2,3))
        ref=table[taps[...,1],taps[...,0]]
        got=ref.copy()
        for lane in range(32):
            rows=share[:,lane]
            other=slice(0,2) if lane%2 else slice(2,4)
            got[rows,lane,other]=ref[rows,lane^1,other]
        assert np.array_equal(ref,got)
        print('scale, paired fraction, mean loads',scale,share.mean(),4-2*share.mean())


def projection():
    # Compare guarded FP32 cell acceptance to a separate FP64 point test.
    rng=np.random.default_rng(84)
    n=65536
    def vectors():
        return rng.uniform(-1,1,(n,3)).astype(np.float32)
    def dot(x,y):
        return (x*y).sum(1)
    d=vectors()
    x,y=.3*vectors(),.3*vectors()
    u,v=vectors(),vectors()
    p=d*.5-.3*(u+v)+.1*vectors()
    a,b=rng.random((2,n,1),dtype=np.float32)
    ray=(d+a*x+b*y).astype(float)
    def inside(direction):
        h=np.cross(direction,v)
        k=np.cross(-p,u)
        det=dot(h,u)
        D=abs(det)
        U,V,T=[np.sign(det)*dot(s,t) for s,t in ((-p,h),(direction,k),(v,k))]
        return ((dot(direction,direction)>.04)&
                (D*D>1e-6*dot(u,u)*dot(v,v)*dot(direction,direction))&
                (U>.002*D)&(V>.002*D)&(U+V<.998*D)&(T>.001*D)&(T<.999*D))
    accepted=np.zeros(n,bool)
    for level in (1,2,4):
        start=d+x*np.floor(a*level)/level+y*np.floor(b*level)/level
        accepted|=inside(start)&inside(start+x/level)&inside(start+y/level)&inside(start+(x+y)/level)
        print('grid, cumulative accepts',level,accepted.sum())
    assert accepted.any()
    m=np.stack([ray,-u,-v],axis=-1)[accepted]
    t,s,r=np.linalg.solve(m,p[accepted,:,None].astype(float))[:,:,0].T
    assert np.all((t>0)&(t<1)&(s>0)&(r>0)&(s+r<1))


if __name__=='__main__':
    projection()
    coverage()
    taps()
