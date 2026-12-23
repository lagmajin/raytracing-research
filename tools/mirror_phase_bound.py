"""Exact geometric pilot coverage on periodic subpixel patterns.

A strip whose projection meets the center pixel may be missed if its interior
avoids every probe. Work in units of 1/32 pixel, including both end gaps.
"""
from itertools import product
from math import hypot

def footprint(radius,square=False):
    return [(x,y) for x in range(-radius,radius+1) for y in range(-radius,radius+1)
            if square or min(abs(x),abs(y))<=1]

def probes(a,b,c,d,px,py,radius,square,shift):
    return [(32*x+(4*((a*(px+x)+b*(py+y))%8)+k+dx)%32,
             32*y+4*((c*(px+x)+d*(py+y))%8)+k)
            for x,y in footprint(radius,square) for k in (1,3)
            for dx in ([0] if shift is None else [0,shift])]

def gap(points,u,v):
    # For a strip (t,t+w) intersecting [lo,hi], t can be outside.
    # Include both bracketing samples to allow lines crossing a pixel edge.
    lo=32*(min(0,u)+min(0,v))
    hi=32*(max(0,u)+max(0,v))
    values=sorted(set(u*x+v*y for x,y in points))
    assert values[0]<lo and values[-1]>hi
    return max(y-x for x,y in zip(values,values[1:]) if y>lo and x<hi)

def bound(pattern,direction,radius=4,square=False,shift=None):
    return max(gap(probes(*pattern,x,y,radius,square,shift),*direction)
               for x,y in product(range(8),repeat=2))

if __name__=="__main__":
    for p in [(1,3,3,1),(1,3,3,2)]:
        for n in [(1,0),(0,1),(1,1),(1,-1),(2,1),(2,-1),(1,2),(1,-2)]:
            g=bound(p,n)
            print(p,n,g,g/32/hypot(*n))
            if n in ((1,0),(0,1)):
                assert g==2

    normals=[(1,0),(0,1),(1,1),(1,-1),(2,1),(2,-1),(1,2),(1,-2)]
    for shift,expected in [(None,[2,2,8,8,14,14,14,14]),(10,[2,2,4,4,10,6,6,8])]:
        gaps=[bound((0,1,7,1),n,square=True,shift=shift) for n in normals]
        print("square",shift,gaps)
        assert gaps==expected
