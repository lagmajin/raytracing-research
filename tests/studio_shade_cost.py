"""Sanity checks for the fused-shading timing report and zero upper bound."""
import itertools
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from studio_shade_cost import estimates, read_stage

with TemporaryDirectory() as directory:
    file = Path(directory) / 'stages.log'
    file.write_text(''.join(f'{api} base intersection material shadow (ms) 1 {n} 3\n'
                            for api in ('dxr','vulkan') for n in (10, 50, 11)))
    full = read_stage(file, 'vulkan', 'base')
    assert full == [10,50,11]
    assert estimates(full, [6,5,7], [7,9,8]) == (6,2,3,11)
    assert estimates(full, [9,9,9], [8,8,8])[1] == -1
    for invalid in ('nan', '-1', '1 2'):
        file.write_text(f'dxr base intersection material shadow (ms) 1 {invalid} 3\n'*3)
        try:
            read_stage(file, 'dxr', 'base')
        except ValueError:
            pass
        else:
            raise AssertionError(invalid)

# For a pure Lambertian surface and arbitrary finite light spectra, direct
# RGB is identically zero iff every channel has a zero factor. Do not
# multiply to test this: a small positive product can underflow.
colors = list(itertools.product((0.,1e-30,1.), repeat=3))
for incoming, tint in itertools.product(colors, repeat=2):
    reject = all(a == 0 or b == 0 for a,b in zip(incoming,tint))
    assert reject == (max(a*b for a,b in zip(incoming,tint)) == 0)
print('Stage accounting and Lambertian support verified')
