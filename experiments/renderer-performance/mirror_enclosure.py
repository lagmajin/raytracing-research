"""CPU interval jets on one 3-D unit-sphere strip, with a constant terminal plane.
Independent of the renderer. All intervals are closed. Assume IEEE double and
correctly rounded sqrt, no flush-to-zero. Reject any ambiguous visibility.
"""
from math import inf, nextafter, sqrt


class I:
    def __init__(self,a,b=None):
        self.a,self.b=a,a if b is None else b

    def __add__(self,x):
        x=interval(x)
        return I(nextafter(self.a+x.a,-inf),nextafter(self.b+x.b,inf))

    __radd__=__add__

    def __neg__(self):
        return I(-self.b,-self.a)

    def __mul__(self,x):
        x=interval(x)
        v=[a*b for a in (self.a,self.b) for b in (x.a,x.b)]
        return I(nextafter(min(v),-inf),nextafter(max(v),inf))

    __rmul__=__mul__

    def inv(self):
        if self.a<=0<=self.b:
            raise ArithmeticError()
        return I(nextafter(1/self.b,-inf),nextafter(1/self.a,inf))

    def root(self):
        if self.a<=0:
            raise ArithmeticError()
        return I(nextafter(sqrt(self.a),-inf),nextafter(sqrt(self.b),inf))


def interval(x):
    return x if isinstance(x,I) else I(x)


class J:
    def __init__(self,v,d=0,h=0):
        self.v,self.d,self.h=map(interval,(v,d,h))

    def __add__(self,b):
        b=jet(b)
        return J(self.v+b.v,self.d+b.d,self.h+b.h)

    __radd__=__add__

    def __mul__(self,b):
        b=jet(b)
        return J(self.v*b.v,self.d*b.v+self.v*b.d,self.h*b.v+2*self.d*b.d+self.v*b.h)

    __rmul__=__mul__

    def inv(self):
        r=self.v.inv()
        return J(r,-self.d*r*r,2*self.d*self.d*r*r*r+(-self.h)*r*r)

    def root(self):
        r=self.v.root()
        d=self.d*(2*r).inv()
        return J(r,d,(self.h+(-2)*d*d)*(2*r).inv())


def jet(x):
    return x if isinstance(x,J) else J(x)


def reflect(x,plane):
    # Incoming parallel rays (0,0,-1); y is a nonzero constant.
    y=J(0.125)
    z=(1+(-1)*x*x+(-1)*y*y).root()
    dz=2*z*z+(-1)
    if dz.v.a<=0:
        raise ArithmeticError()
    t=(plane+(-1)*z)*dz.inv()
    return [x+2*t*x*z,y+2*t*y*z]


def footprint(x,h,plane):
    base=reflect(J(x,1),plane)
    delta=I(-h,h)
    domain=reflect(J(I(x)+delta,1),plane)
    return [a.v+a.d*delta+0.5*b.h*I(0,nextafter(h*h,inf)) for a,b in zip(base,domain)]


def classify(x,h,obstacles,terminal):
    if not terminal:
        return None
    try:
        for z,left,right in obstacles:
            hit=footprint(x,h,z)[0]
            if hit.b>=left and hit.a<=right:
                return None
        u=footprint(x,h,3)[0]
        if u.b<0:
            return 0
        if u.a>0:
            return 1
    except ArithmeticError:
        pass
    return None


if __name__=='__main__':
    for label,obstacles,terminal in [('emission',[],True),('occluder',[(2,-.7,.4)],True),
                                      ('wire',[(2,.10000,.10001)],True),('bounce',[],False)]:
        used=0
        for i in range(-96,97):
            x,h=i/128,1/256
            prediction=classify(x,h,obstacles,terminal)
            if prediction is None:
                continue
            used+=1
            for j in range(-32,33):
                u=x+h*j/32
                z=sqrt(1-u*u-.125**2)
                def at(t):
                    return u+2*u*z*(t-z)/(2*z*z-1)
                assert all(not (a<=at(t)<=b) for t,a,b in obstacles)
                assert (at(3)>0)==prediction
        print(label,used,'/193')
