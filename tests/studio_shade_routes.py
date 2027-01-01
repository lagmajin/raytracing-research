"""CPU invariants for the daylight mixture and split shade ownership."""
import numpy as np

for count in (7,10,63,255):
    # Test both sides of each float32 interval boundary.
    edges = np.asarray([0., .125]+[.125+.875*i/count for i in range(1,count+1)],np.float32)
    picks = np.concatenate((edges,np.nextafter(edges,np.float32(0)),np.nextafter(edges,np.float32(1))))
    picks = picks[picks<1]
    for sun in (0,count//2,count-1):
        mass = np.float32(.125)
        k = np.where(picks<mass,sun,np.minimum(count-1,
                     (np.maximum(0,picks-mass)*count/(1-mass)).astype(int)))
        hit = np.where(picks<.125,sun,np.minimum(count-1,
                       ((picks-.125)*count/.875).astype(int)))
        assert np.array_equal(k,hit)
        pmf = np.full(count,.875/count)
        pmf[sun] += .125
        assert abs(pmf.sum()-1.) < 1e-12
        assert np.allclose(pmf[k]*count,np.where(hit==sun,.875+.125*count,.875))

for size in (1,63,64,65,97):
    # Empty pixels, surface categories 0..2, and non-surface category 3.
    bins = np.arange(size)%5-1
    tag = np.where(bins<0,0,np.where(bins==3,2,1))
    owners = np.concatenate([np.flatnonzero(tag==j) for j in (1,2)])
    assert np.array_equal(np.sort(owners),np.flatnonzero(bins>=0))
print('Daylight interval boundaries and split dispatch ownership verified')
