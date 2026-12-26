"""Exercise NFF scene conversion and CPU/DXR rendering."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().parents[1] / 'tools/nff_to_rt.py'
NFF = '''# Haines NFF
v
from 0 0 4
at 0 0 0
up 0 1 0
angle 40
hither 0.1
resolution 24 16
b 0.1 0.1 0.1
l 0 2 1 1 0.5 0.25
f 0.8 0.4 0.2 0.5 0.1 20 0 1.5
p 3
-1 -1 0
1 -1 0
0 1 0
f 0.1 0.8 0.2 0.75 0 10 0 1.5
s 0 0 -1 0.25
'''


def run(*args, ok=True):
    p = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    assert (p.returncode == 0) == ok, (p.stdout, p.stderr)
    return p


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, scene = root/'scene.nff', root/'scene.rt'
        source.write_text(NFF)
        result = run(sys.executable, TOOL, source, scene, '--light-size', '.1', '--light-radiance', '10')
        assert 'point lights' in result.stderr and 'specular' in result.stderr and 'hither' in result.stderr and 'environment illumination' in result.stderr
        text = scene.read_text()
        expected_fov = math.degrees(2*math.atan(math.tan(math.radians(40)/2)*24/15))
        camera = next(line for line in text.splitlines() if line.startswith('camera ')).split()
        assert abs(float(camera[-1])-expected_fov) < 1e-12
        assert 'triangle nff_mat_0' in text and 'sphere nff_mat_1' in text
        assert 'material nff_light_0 light 10 5 2.5' in text
        before = scene.read_bytes()
        run(sys.executable, TOOL, source, scene, '--force', '--light-size', '1e-10', ok=False)
        assert scene.read_bytes() == before
        run(sys.executable, TOOL, source, scene, ok=False)
        assert scene.read_bytes() == before
        for name, bad in (
            ('transparent', NFF.replace('20 0 1.5', '20 0.5 1.5')),
            ('unsupported', NFF.replace('p 3', 'pp 3')),
            ('short-polygon', NFF.replace('p 3', 'p 200')),
            ('bad-camera', NFF.replace('at 0 0 0', 'at 0 0 4')),
            ('one-row', NFF.replace('resolution 24 16', 'resolution 24 1')),
            ('negative-light', NFF.replace('l 0 2 1 1 0.5 0.25', 'l 0 2 1 -1 0 0')),
        ):
            source.write_text(bad)
            run(sys.executable, TOOL, source, scene, '--force', ok=False)
            assert scene.read_bytes() == before, name
        source.write_text(NFF.replace('up 0 1 0', 'up 0 1e-200 0'))
        run(sys.executable, TOOL, source, root/'tiny-up.rt', '--light-size', '.1', '--light-radiance', '10')
        assert (root/'tiny-up.rt').read_bytes() == scene.read_bytes()
        source.write_text(NFF.replace('s 0 0 -1 0.25', 's 1e100 0 -1 0.25'))
        far = run(sys.executable, TOOL, source, root/'far.rt')
        assert 'float32' in far.stderr
        source.write_text(NFF)
        output = root/'render.pfm'
        flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
        run(renderer, scene, output, 4, 42, 3, *flags)
        magic, dims, scale, payload = output.read_bytes().split(b'\n', 3)
        assert magic == b'PF' and dims == b'24 16' and float(scale) == -1
        values = struct.unpack('<'+str(24*16*3)+'f', payload)
        assert all(math.isfinite(x) for x in values) and max(values) > 0
        # The emitted scene must be identical to the same independently written primitives.
        manual = root/'manual.rt'
        manual.write_text(f'''size 24 16
camera 0 0 4 0 0 0 0 1 0 {expected_fov:.17g}
env .1 .1 .1
material a diffuse .4 .2 .1
material b diffuse .075 .6 .15
material light light 10 5 2.5
quad light -.05 2 .95 .1 0 0 0 0 .1
triangle a -1 -1 0 2 0 0 1 2 0
sphere b 0 0 -1 .25
''')
        ref = root/'manual.pfm'
        run(renderer, manual, ref, 4, 42, 3, *flags)
        assert ref.read_bytes() == output.read_bytes()
        source.write_text(NFF+'c\n0 -0.5 0 0.3\n0 0.5 0 0.3\nc\n0 -0.5 -1 0.3\n0 0.5 -1 0\n')
        cone_scene = root/'cones.rt'
        cone_result = run(sys.executable, TOOL, source, cone_scene, '--cone-segments', '4')
        assert '4 flat-sided segments' in cone_result.stderr
        # One input triangle, 8 side triangles for the cylinder, 4 for the cone; no caps.
        assert cone_scene.read_text().count('triangle ') == 13
        cone_image = root/'cones.pfm'
        run(renderer, cone_scene, cone_image, 4, 42, 3, *flags)
        assert cone_image.read_bytes() != output.read_bytes()
        for extra in ('c\n0 0 0 -1\n0 1 0 -1\n', 'c\n0 0 0 1\n0 0 0 0\n', 'c\n0 0 0 1e-14\n0 1 0 0\n'):
            source.write_text(NFF+extra)
            run(sys.executable, TOOL, source, root/'bad-cone.rt', ok=False)
            assert not (root/'bad-cone.rt').exists()
        source.write_text(NFF)
        run(sys.executable, TOOL, source, root/'bad-segments.rt', '--cone-segments', '2', ok=False)


if __name__ == '__main__': main()
