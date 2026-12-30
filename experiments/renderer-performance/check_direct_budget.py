"""Small independent checks of the two-ID proposal and solid-angle formulas."""
import math
import numpy as np


def triangle(a,b,c):
    x,y,z=[np.linalg.norm(v) for v in (a,b,c)]
    return 2*math.atan2(abs(a@np.cross(b,c)), x*y*z+(a@b)*z+(b@c)*x+(c@a)*y)


def check():
    for distance in (0.01,1,100):
        a=np.array([-1,-1,distance])
        b=a+[2,0,0]
        c=a+[0,2,0]
        result=triangle(a,b,c)+triangle(b,b+c-a,c)
        expected=4*math.atan(1/(distance*math.sqrt(distance*distance+2)))
        assert math.isclose(result,expected,rel_tol=1e-11)
    for n in (2,3,16,128):
        for prior in (0,n-1):
            for p in (0,0.1,0.5,1):
                prob=np.full(n,15/(16*n))
                prob[0]+=(1-p)/16
                prob[prior]+=p/16
                assert np.all(prob>0) and np.isclose(sum(prob),1)
                # Enumerate the pre-remap draw, including varying roulette probability.
                contribution=np.arange(1,n+1,dtype=float)**2
                estimate=0.
                for k in range(n):
                    survival=0.55+0.45*k/n
                    for selected,mass in [(k,15/16),(0,(1-p)/16),(prior,p/16)]:
                        scale=1/(15/16+((1-p)*(selected==0)+p*(selected==prior))*n/16)
                        estimate+=mass/n*survival*scale*n*contribution[selected]/survival
                assert np.isclose(estimate,contribution.sum(),rtol=1e-12)


if __name__=='__main__':
    check()
    print('3 solid angles and 32 proposal cases passed')
