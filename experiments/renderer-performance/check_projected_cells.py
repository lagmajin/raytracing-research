"""Exact int64 test of four-corner inclusion on a small rational 3D grid."""
import numpy as np


def covers(origin, endpoints, tri):
    # All coordinates are in units of 1/16. Strict interior, both orientations.
    a,b,c=tri
    u,v=b-a,c-a
    s=origin-a
    d=endpoints-origin
    p=np.cross(d,v)
    q=np.cross(s,u)
    det=p@u
    sign=np.sign(det)
    t=sign*(q@v)
    x,y=sign*(p@s),sign*(d@q)
    return (x>0)&(y>0)&(x+y<abs(det))&(t>0)&(t<abs(det))


def reference(origin, endpoints, tri):
    # Plane intersection in homogeneous coordinates + three oriented edge tests.
    a,b,c=tri
    n=np.cross(b-a,c-a)
    d=endpoints-origin
    denom=d@n
    numer=(a-origin)@n
    good=(numer*denom>0)&(abs(numer)<abs(denom))
    for u,v in zip(tri,np.roll(tri,-1,axis=0)):
        offset=(origin-u)*denom[...,None]+numer*d
        good&=(np.cross(v-u,offset)@n)*np.sign(denom)>0
    return good


def adjacent_mask(grid):
    # The halfway cross and the selected outer edge suffice for a pair.
    bits=sum(1 << k for k in range(4) if grid[2*(k>>1),2*(k&1)])
    if bits not in (3,12,5,10):
        return None
    horizontal=bits in (3,12)
    g=grid if horizontal else grid.T
    kept=bits
    if not g[1,0]:
        kept &= 10 if horizontal else 12
    if not g[1,2]:
        kept &= 5 if horizontal else 3
    if kept==bits or kept==0:
        return kept
    outer=0 if bits in (3,5) else 2
    return kept if g[1,1] and g[outer,1] else 0


def main():
    rng=np.random.default_rng(402)
    o=np.zeros(3,dtype=np.int64)
    x,y=np.meshgrid(np.arange(-8,9),np.arange(-8,9))
    ends=np.stack([x,y,32+2*x+y],axis=-1)
    passed=checked=halves=adjacent=0
    for _ in range(512):
        tri=rng.integers(-32,33,(3,3))
        tri[:,2]=rng.integers(1,18,3)
        truth=reference(o,ends,tri)
        assert np.array_equal(truth,covers(o,ends,tri))
        # Adjacent corner pairs with both midpoint witnesses cover
        # the full half-rectangle, including its center and the side edge.
        for half in (truth[:9,:],truth[8:,:],truth[:,:9],truth[:,8:]):
            if half[np.ix_([0,-1],[0,-1])].all():
                assert half.all()
                halves+=1
        grid=truth[::8,::8]
        mask=adjacent_mask(grid)
        if mask is not None:
            adjacent+=1
            expected=sum(1 << (2*y+x) for y in range(2) for x in range(2)
                         if grid[y:y+2,x:x+2].all())
            assert mask==expected
        for j in [0,8]:
            for i in [0,8]:
                tile=truth[j:j+9,i:i+9]
                checked+=1
                if tile[::8,::8].all():
                    assert tile.all()
                    passed+=1
    assert 0<passed<checked and halves>0
    assert adjacent>0
    print("certified half rectangles",halves,"adjacent masks",adjacent)
    # Different witnesses at the corners do not prove a covered center.
    ends[:,:,2]=32
    union=np.zeros_like(x,dtype=bool)
    for u in [-4,4]:
        for v in [-4,4]:
            tri=np.array([[u-1,v-1,16],[u+2,v-1,16],[u,v+2,16]])
            union|=covers(o,ends,tri)
    assert union[::16,::16].all() and not union[8,8]
    print('cells',checked,'certified',passed,'mixed witness hole',not union[8,8])


if __name__=='__main__':
    main()
