"""Numerical check of the conditional cosine / emission cone mixture."""
import numpy as np
from pathlib import Path
from tempfile import TemporaryDirectory
from studio_emission import EmissionGuides, power_table, packed_area


def check_packing(local=False):
    g = EmissionGuides(local=local)
    g.points = [(1., 2., 3., 1., np.pi), (5., 6., 7., 2., np.pi)]
    with TemporaryDirectory() as folder:
        path = Path(folder)/'example.wfl'
        for count in (1, 3, 4, 6, 255):
            rows = np.arange(count*16).reshape(count, 16)
            text = f'{count} 0 1\n'+''.join(' '.join(map(str,row))+'\n' for row in rows)
            path.write_text(text)
            g.pack(path)
            if count < 4:
                assert path.read_text() == text
                continue
            packed = np.loadtxt(path,skiprows=1)
            np.testing.assert_array_equal(packed[0],rows[0])
            np.testing.assert_array_equal(np.delete(packed,[7,11],axis=1),
                                          np.delete(rows,[7,11],axis=1))
            assert tuple(packed[1,[7,11]]) == (-1702 if local else -1701,min((count-2)//2,2))
            if count >= 6:
                np.testing.assert_allclose(packed[2:6,[7,11]].reshape(2,4),
                                           [[1,2,3,1],[5,6,7,1]])


def check_contribution(power=False, receiver=False):
    g = EmissionGuides(contribution=True, power=power, receiver=receiver)
    g.points = [(1.,2.,3.,.5,1.), (5.,6.,7.,1.,2.)]
    with TemporaryDirectory() as folder:
        path = Path(folder)/'emission.wfl'
        for count in (4,5,8,255):
            rows = np.arange(count*16).reshape(count,16)
            path.write_text(f'{count} 0 1\n'+''.join(' '.join(map(str,row))+'\n' for row in rows))
            g.pack(path)
            packed = np.loadtxt(path,skiprows=1)
            if count < 5:
                np.testing.assert_array_equal(packed,rows)
                continue
            np.testing.assert_array_equal(packed[0], rows[0])
            np.testing.assert_array_equal(np.delete(packed,[7,11],axis=1),
                                          np.delete(rows,[7,11],axis=1))
            marker = -1705 if receiver else -1704 if power else -1703
            assert tuple(packed[1,[7,11]]) == (marker,min((count-2)//3,2))
            if count >= 8:
                fields = packed[2:8,[7,11]].reshape(2,6)
                if power:
                    words = fields[:,5].astype('f').view(np.uint32)
                    np.testing.assert_array_equal(words & 4095, power_table([1.,2.]))
                    fields[:,5] = (words & np.uint32(0xfffff000)).view('f')
                np.testing.assert_allclose(fields[:,4:],[[2,1],[2,2]])


def check_power_table():
    rng = np.random.default_rng(42)
    for n in range(1, 9):
        for w in [np.ones(n), np.eye(n)[0], *rng.lognormal(0, 3, (50, n))]:
            reconstructed = np.zeros(n)
            for i, entry in enumerate(power_table(w)):
                area = np.float32(10**rng.uniform(-12, 12))
                bits = int(np.float32(str(packed_area(area, entry))).view(np.uint32))
                assert bits & 4095 == entry
                decoded = np.uint32(bits & 0xfffff000).view('f')
                assert 0 <= (area-decoded)/area < 2**-11
                p = (bits & 511)/511
                reconstructed[i] += p/n
                reconstructed[(bits >> 9) & 7] += (1-p)/n
            assert np.max(abs(reconstructed-w/w.sum())) <= .5/511


def trial(facing, width, n=1_000_000, local=False, visibility=None):
    rng = np.random.default_rng(42)
    a, b, pick = rng.random((3, n))
    q = facing / 8
    if local:
        sin2 = width*(2-width)
        q = min(.0625, .5*facing*sin2) if sin2 >= 2.25/1024 else 0
    if visibility is not None:
        score = .5*facing*2*min(width*(2-width),.01)*visibility
        q = .125*score/(score+.005)
    guided = pick < q
    z = np.where(guided, 1-a*width, np.sqrt(1-a))
    shared = facing*z + np.sqrt((1-facing*facing)*(1-z*z))*np.cos(2*np.pi*b)
    normal = np.maximum(0, np.where(guided, shared, z))
    cone = np.where(guided, z, shared) >= 1-width
    pdf_pi = (1-q)*normal + q*cone/(2*width)
    weight = normal/pdf_pi
    assert abs(weight.mean()-1) < .002
    # Integrate a constant light inside the cone above the horizon.
    if facing > np.sqrt(width*(2-width)):
        target = facing*width*(2-width)
        guided_light = weight*cone
        if local:
            assert abs(guided_light.mean()-target) < 5*np.sqrt(target/(n*(1-q)))
        else:
            assert abs(guided_light.mean()/target-1) < .02
        print(facing, width, weight.mean(), guided_light.mean(), target,
              guided_light.var()/(target*(1-target)))
    else:
        print(facing, width, weight.mean(), 'partial cone')


def check_receiver():
    # The packed alpha must survive floating-point RGB accumulation.
    for cell in (1, 2, 0x7ffff, 0xfffff):
        for group in range(8):
            for vote in (0, 1):
                word = int(np.float32((cell << 4) | (group << 1) | vote))
                assert (word >> 4, (word >> 1) & 7, word & 1) == (cell, group, vote)
    # Normal-incidence GGX VNDF. Integrate the conditional estimator
    # including rejected below-horizon reflections (zero contribution).
    u = (np.arange(200000)+.5)/200000
    for alpha in (.09, .3, .9):
        a2 = alpha**2
        nl = 2*(1-u)/(1-u+a2*u)-1
        def response(z):
            z = np.maximum(z, 0.)
            return 2*z/(z+np.sqrt(a2+(1-a2)*z*z))
        for width in (.02, .4):
            q = .0625
            def corrected(z):
                density = a2/(4*np.pi*(1-(1-a2)*(.5+.5*z))**2)
                mix = (1-q)*density + (z >= 1-width)*q/(2*np.pi*width)
                return response(z)*density/mix
            mean = (1-q)*corrected(nl).mean()+q*corrected(1-width*u).mean()
            assert abs(mean-response(nl).mean()) < 1e-5


def check_pair():
    # Exact discrete oracle for the two-candidate draw. The second group
    # must cover every other slot once, including non-power-of-two counts.
    for count in range(2, 9):
        powers = np.arange(1, count+1, dtype=float)
        for weights in (np.ones(count), powers, powers[::-1]):
            probs = np.zeros(count)
            for i in range(count):
                others = [(i+1+k) % count for k in range(count-1)]
                assert set(others) == set(range(count)) - {i}
                for j in others:
                    p = weights[j]/(weights[i]+weights[j])
                    probs[i] += 1-p
                    probs[j] += p
            probs /= count*(count-1)
            np.testing.assert_allclose(probs.sum(), 1)
            if weights.min() == weights.max():
                np.testing.assert_allclose(probs, 1/count)
            else:
                assert np.all(np.diff(probs[np.argsort(weights)]) > 0)


if __name__ == '__main__':
    check_pair()
    check_packing()
    check_packing(local=True)
    check_contribution()
    check_contribution(power=True)
    check_contribution(receiver=True)
    check_receiver()
    check_power_table()
    for visibility in (.5,.2,.05,1.):
        trial(.8,.1,visibility=visibility)
    for view in (1., .5, .11):
        for cap in (.001, .1, .6):
            trial(view, cap)
            trial(view, cap, local=True)
