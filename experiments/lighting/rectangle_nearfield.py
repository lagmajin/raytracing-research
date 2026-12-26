#!/usr/bin/env python3
"""Synthetic rectangular Lambert luminaire: exact and midpoint irradiance."""
import math
import time

def exact(length,width,height,flux):
    # For parallel differential receiver below the centre, E=L times
    # the projected solid angle of the emitting rectangle.
    a,b=length/2,width/2
    luminance=flux/(math.pi*length*width)
    # Integrate x first: 4 atan(ab/(h sqrt(h²+a²+b²))) is the
    # ordinary solid angle, not the projected solid angle required here.
    # Projected solid angle: 2[a/sqrt(h²+a²)*atan(b/sqrt(h²+a²)) + symmetric].
    return 2*luminance*(a/math.sqrt(height**2+a*a)*math.atan(b/math.sqrt(height**2+a*a))+
                        b/math.sqrt(height**2+b*b)*math.atan(a/math.sqrt(height**2+b*b)))

def midpoint(length,width,height,flux,n):
    luminance=flux/(math.pi*length*width); total=0.0
    for i in range(n):
        x=length*((i+.5)/n-.5)
        for j in range(n):
            y=width*((j+.5)/n-.5); r2=x*x+y*y+height*height
            total+=height*height/(r2*r2)
    return luminance*length*width*total/(n*n)

def main():
    length,width,flux=1.2,.1,2000.
    start=time.perf_counter()
    for h in (.2,.5,1.,2.,4.):
        analytic=exact(length,width,h,flux); numeric=midpoint(length,width,h,flux,400)
        point=flux/(math.pi*h*h)
        error=(point/analytic-1)*100
        assert abs(numeric/analytic-1)<1e-4
        print(f'height_m={h:g} exact_lx={analytic:.6f} midpoint_lx={numeric:.6f} point_lx={point:.6f} point_error_pct={error:.3f}')
    print(f'cpu_numeric_seconds={time.perf_counter()-start:.6f} samples_per_height=160000')

if __name__=='__main__': main()
