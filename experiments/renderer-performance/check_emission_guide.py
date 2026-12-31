"""Numerical check of the conditional cosine / emission cone mixture."""
import numpy as np
from pathlib import Path
from tempfile import TemporaryDirectory
from studio_emission import EmissionGuides


def check_packing():
    g = EmissionGuides()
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
            assert tuple(packed[1,[7,11]]) == (-1701,min((count-2)//2,2))
            if count >= 6:
                np.testing.assert_allclose(packed[2:6,[7,11]].reshape(2,4),
                                           [[1,2,3,1],[5,6,7,1]])


def trial(facing, width, n=1_000_000):
    rng = np.random.default_rng(42)
    a, b, pick = rng.random((3, n))
    q = facing / 8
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
        assert abs(guided_light.mean()/target-1) < .02
        print(facing, width, weight.mean(), guided_light.mean(), target,
              guided_light.var()/(target*(1-target)))
    else:
        print(facing, width, weight.mean(), 'partial cone')


if __name__ == '__main__':
    check_packing()
    for view in (1., .5, .11):
        for cap in (.001, .1, .6):
            trial(view, cap)
