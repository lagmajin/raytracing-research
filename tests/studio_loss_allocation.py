"""CPU checks for Studio pilot packing, overlapping proposals and lobe weights."""
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'experiments/renderer-performance'))
from studio_lamp_energy import allocation, tile_means, spatial_profile, proposal_profile


def test_allocation():
    lamps=[[0]*16 for _ in range(10)]
    lamps[2][7]=-1831
    lamps[5][11]=10+9/256
    rows=['10 0 1']+[' '.join(map(str,l)) for l in lamps]
    before={f'light{i}':1. for i in range(1,11)}
    after=dict(before)
    assert allocation(rows,before,after)==rows
    after.update(light10=.001,light1=.5,light9=.8)
    result=allocation(rows,before,after)
    word=-int(np.float32(result[6].split()[11]))
    assert word&255==0x9a and (word>>8)&255==0x91
    assert float(rows[6].split()[11])==10+9/256
    assert (int(-float(allocation(rows,before,after,16,True)[6].split()[11]))>>8)&15==10
    pa=((word>>16)&15)/64
    pb=((word>>20)&15)/64
    assert pa+pb==4/64
    for leader in (0,8,9):
        mass=.25
        rest=1-mass-pa-pb
        t=(np.arange(65536)+.5)/65536-mass
        k=np.where(t<0,leader,np.where(t<pa,0,np.where(t<pa+pb,8,(t-pa-pb)*10/rest))).astype(int)
        pdf=np.full(10,rest/10)
        pdf[leader]+=mass
        pdf[0]+=pa
        pdf[8]+=pb
        assert np.max(abs(np.bincount(k)/len(t)-pdf))<2/len(t)
        assert abs(np.mean(1/pdf[k])-10)<.001


def test_lobe_weights():
    for p in (1/255,3/255,.08,.12):
      for factor in (4,8,16):
        q=min(.25,factor*p)
        assert np.isclose(q*(p/q),p)
        assert np.isclose((1-q)*((1-p)/(1-q)),1-p)


def test_spatial():
    assert np.allclose(tile_means(np.ones((35,33,3))),np.ones((2,2)))
    rows=['10']+['0 0 0 0 0 0 0 0']*9+['0 0 0 4 0 0 0 -1834']
    loss=np.zeros((3,4,4))
    assert spatial_profile(rows,{'light10':loss},128,128)==rows
    loss[2,1,3]=1
    result=spatial_profile(rows,{'light10':loss},128,128)
    assert int(result[10].split()[7])==(73<<16)+(1<<7)
    assert rows[10].endswith('-1834')


def test_proposals():
    rows=['10']+[' '.join(['0']*16)]*10
    def field(i,j,value):
        f=rows[i].split()
        f[j]=str(value)
        rows[i]=' '.join(f)
    field(3,7,-1831)
    field(6,11,10+9/256)
    field(7,7,2)
    field(2,3,2)
    field(2,15,.015)
    for mode,expected in [('uniform',0),('sun-only',2),('indirect-sun',2.5)]:
        result=proposal_profile(rows,mode)
        assert float(result[6].split()[11])==0
        assert float(result[7].split()[7])==expected
        assert rows[:6]==result[:6] and rows[8:]==result[8:]
    for mode,expected in [('tempered-sun',2.25),('strong-sun',2.75)]:
        result=proposal_profile(rows,mode)
        assert result[6]==rows[6]
        assert float(result[7].split()[7])==expected
    assert float(rows[6].split()[11])==10+9/256
    tagged=proposal_profile(proposal_profile(rows,'tempered-sun'),'sun-mis')
    assert float(tagged[7].split()[7])==2.375
    assert tagged[2]==rows[2]
    combined=proposal_profile(tagged,'projected-sun')
    assert combined==proposal_profile(proposal_profile(proposal_profile(rows,'tempered-sun'),'projected-sun'),'sun-mis')
    assert float(combined[7].split()[7])==2.4375
    try:
        proposal_profile(tagged,'sun-mis')
    except ValueError:
        pass
    else:
        raise AssertionError('Double tagging must fail')


def test_sun_cone():
    # Normal-incidence irradiance is independent of the normalized disk size.
    u=(np.arange(8192,dtype=np.float32)+.5)/8192
    for sine in (0.,1e-5,.015,.5,1.):
        s2=np.float32(sine*sine)
        inv=np.float32(1)/(np.float32(1)+np.sqrt(np.float32(1)-s2))
        t=u*s2*inv
        sin2=t*(2-t)
        assert np.all((sin2>=0)&(sin2<=1))
        cosine=np.sqrt(1-sin2)
        assert abs(np.mean(cosine*2*inv,dtype=np.float64)-1)<2e-6
        if sine:
            assert sin2[-1]>0
    # Fixed nonnegative contribution. A matched proposal ratio preserves
    # the unclamped mean but not the result of clipping after division.
    p=np.array([.1,.25,.5])
    x=.4
    assert np.allclose(p*(x/p),x)
    assert np.allclose(p*np.minimum(x/p,1),[.1,.25,.4])
    # Pure cosine BSDF, equal sample counts, power heuristic.
    ratio=4*np.sin(.029997749254107475/4)**2/.05
    assert 0 < 1-1/(1+ratio**2) < 2.1e-5


def test_disk_mis():
    # Constant Lambertian receiver normal to a normalized uniform disk.
    # Change discrete proposal mass and angular radius independently.
    u=(np.arange(8192)+.5)/8192
    for sine in (.015,.5,1.):
        t=sine**2/(1+np.sqrt(1-sine**2))
        cosine=1-u*t
        for p in (.05,.1,.8):
            q=2*t*cosine
            bsdf=q*q/(p*p+q*q)
            nee=1/(1+(q/p)**2)
            assert np.max(np.abs(nee+bsdf-1))<1e-14
            # Integrate the two estimators using the same solid-angle measure.
            result=np.mean(2*t*cosine*(nee+bsdf))/sine**2
            assert abs(result-1)<1e-12


if __name__=='__main__':
    test_disk_mis()
    test_sun_cone()
    test_proposals()
    test_spatial()
    test_allocation()
    test_lobe_weights()
    print('Loss allocation and lobe weights passed')
