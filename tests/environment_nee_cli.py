"""CPU environment NEE/MIS estimates and compatibility checks."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def render(exe, folder, name, scene, flags=(), spp=32768, depth=2, ok=True):
    path, out = folder/(name+'.rt'), folder/(name+'.pfm')
    path.write_text(scene, encoding='ascii')
    result = subprocess.run([str(exe), str(path), str(out), str(spp), '1099', str(depth), *flags], text=True, capture_output=True)
    assert (result.returncode == 0) == ok, result.stderr
    if not ok: return result.stderr
    data = out.read_bytes()
    assert data.startswith(b'PF\n1 1\n-1.0\n'), data[:30]
    return struct.unpack('<3f', data[-12:])


def main():
    exe=Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        common='size 1 1\ncamera 0 0 4 0 0 0 0 1 0 10\nmaterial base diffuse .8 .8 .8\nquad base -100 -100 0 200 0 0 0 200 0\nenv 1 1 1\n'
        for mode in (('--env-nee',), ('--env-nee','--terminal-nee'), ()):
            value=render(exe,d,'flat'+str(len(mode)),common,mode)
            assert max(abs(c-.8) for c in value)<.025, (mode,value)
        mirror=common.replace('base diffuse','base mirror')
        assert all(abs(c-.8)<1e-6 for c in render(exe,d,'mirror',mirror,('--env-nee',),64))
        miss=common.replace('camera 0 0 4 0 0 0','camera 0 0 4 0 0 5')
        assert render(exe,d,'miss',miss,('--env-nee',),64)==(1.,1.,1.)
        blocked=common+'material block diffuse 0 0 0\nquad block -100 -100 1 99 0 0 0 200 0\nquad block 1 -100 1 99 0 0 0 200 0\nquad block -1 -100 1 2 0 0 0 99 0\nquad block -1 1 1 2 0 0 0 99 0\n'
        blocked_value=render(exe,d,'blocked',blocked,('--env-nee',),32768)
        assert .3 < max(blocked_value) < .5, blocked_value
        pixels=[0.0]*24
        pixels[9:12]=[12.,6.,2.]
        (d/'sky.pfm').write_bytes(b'PF\n4 2\n-1.0\n'+struct.pack('<24f',*pixels))
        sky=common.replace('env 1 1 1','envmap sky.pfm')
        importance=render(exe,d,'importance',sky,('--env-nee',),131072)
        baseline=render(exe,d,'baseline',sky,(),131072)
        assert all(abs(a-b)<.035*max(a,b,0.01) for a,b in zip(importance,baseline)), (importance,baseline)
        for option in (('--env-nee','--no-nee'),('--env-nee','--path-sobol'),('--env-nee','--direct-bound','0.1'),
                       ('--env-nee','--prefix-depth','1'),('--env-nee','--edge-pilot','4'),
                       ('--env-nee','--clear-segments'),('--env-nee','--emitter-cv')):
            assert '--env-nee' in render(exe,d,'invalid',common,option,1,ok=False)


if __name__=='__main__': main()
