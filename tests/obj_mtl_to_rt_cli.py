"""Test OBJ+MTL material and texture import against independently authored scenes."""
from pathlib import Path
import subprocess
import sys
import tempfile

try:
    from PIL import Image
    import numpy  # noqa: F401
except ImportError:
    raise SystemExit(77)

TOOL = Path(__file__).resolve().parents[1] / 'tools/obj_mtl_to_rt.py'


def run(*args, ok=True):
    p = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    assert (p.returncode == 0) == ok, (p.stdout, p.stderr)
    return p


def main():
    renderer = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        image = Image.new('RGB', (2, 2))
        image.putdata([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)])
        image.save(root/'image.png')
        mtl = 'newmtl wall\nKd 0.25 0.5 0.75\nKs 0 0 0\nmap_Kd image.png\n'
        (root/'materials.mtl').write_text(mtl)
        obj = ('mtllib materials.mtl\nv -1 -1 0\nv 1 -1 0\nv 0 1 0\n'
               'vt 0 1\nvt 1 1\nvt 0.5 0\nvn 0 0 1\nusemtl wall\nf -3/-3/-1 -2/-2/-1 -1/-1/-1\n')
        (root/'input.obj').write_text(obj)
        result = run(sys.executable, TOOL, root/'input.obj', root/'output', '--material-prefix', 'chair')
        assert 'Ks' in result.stderr
        mesh = (root/'output/mesh.obj').read_text()
        assert 'vt 0 0\nvt 1 0\nvt 0.5 1\n' in mesh
        assert 'usemtl chair_mat_0' in mesh and 'f 1/1/1 2/2/1 3/3/1' in mesh
        scene = (root/'output/scene.rt').read_text()
        assert 'material chair_mat_0 diffuse 0.25 0.5 0.75' in scene
        assert 'albedo-map chair_mat_0 texture_0.pfm' in scene
        before = (root/'output/scene.rt').read_bytes()
        run(sys.executable, TOOL, root/'input.obj', root/'output', ok=False)
        assert (root/'output/scene.rt').read_bytes() == before
        manual = ('v -1 -1 0\nv 1 -1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt .5 1\n'
                  'vn 0 0 1\nf 1/1/1 2/2/1 3/3/1\n')
        (root/'manual.obj').write_text(manual)
        common = 'size 24 24\ncamera 0 0 4 0 0 0 0 1 0 36\nenv .6 .6 .6\n'
        (root/'import.rt').write_text(common+'include output/scene.rt\n')
        (root/'manual.rt').write_text(common+'material m diffuse .25 .5 .75\nalbedo-map m output/texture_0.pfm\nobj m manual.obj\n')
        outputs = []
        for name in ('import', 'manual'):
            output = root/(name+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            run(renderer, root/(name+'.rt'), output, 3, 42, 3, *flags)
            outputs.append(output.read_bytes())
        assert outputs[0] == outputs[1]
        (root/'untextured.rt').write_text(common+'material m diffuse .25 .5 .75\nobj m manual.obj\n')
        untextured = root/'untextured.pfm'
        flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
        run(renderer, root/'untextured.rt', untextured, 3, 42, 3, *flags)
        assert untextured.read_bytes() != outputs[0], 'base color texture did not affect the rendered image'
        # Loader normalization must not underflow or overflow for finite input normals.
        normal_outputs = []
        for label, magnitude in (('tiny-normal', '1e-300'), ('large-normal', '1e300')):
            (root/'input.obj').write_text(obj.replace('vn 0 0 1', f'vn {magnitude} 0 {magnitude}'))
            run(sys.executable, TOOL, root/'input.obj', root/label)
            (root/(label+'.rt')).write_text(common+f'include {label}/scene.rt\n')
            out = root/(label+'.pfm')
            flags = ['--no-stats', '--compact-mesh'] if dxr else ['--single8']
            run(renderer, root/(label+'.rt'), out, 3, 42, 3, *flags)
            normal_outputs.append(out.read_bytes())
        assert normal_outputs[0] == normal_outputs[1]
        (root/'far.obj').write_text('v 1e40 0 0\nv 1.00001e40 0 0\nv 1e40 1e35 0\nf 1 2 3\n')
        warning = run(sys.executable, TOOL, root/'far.obj', root/'far')
        assert 'float32' in warning.stderr
        # Unsupported materials or invalid topology must not create partial output.
        for name, bad_obj, bad_mtl in [
            ('unknown', obj.replace('usemtl wall', 'usemtl missing'), mtl),
            ('alpha', obj, mtl+'d .5\n'),
            ('no-uv', obj.replace('f -3/-3/-1 -2/-2/-1 -1/-1/-1', 'f 1 2 3'), mtl),
            ('tiny', obj.replace('v 1 -1 0', 'v -0.999999999999999 -1 0'), mtl),
            ('bad-index', obj.replace('-3/-3/-1', '-9/-3/-1'), mtl),
        ]:
            (root/'input.obj').write_text(bad_obj)
            (root/'materials.mtl').write_text(bad_mtl)
            run(sys.executable, TOOL, root/'input.obj', root/name, ok=False)
            assert not (root/name).exists()
        (root/'input.obj').write_text(obj)
        (root/'materials.mtl').write_text(mtl)
        run(sys.executable, TOOL, root/'input.obj', root/'top', '--uv-origin', 'top')
        assert 'vt 0 1\nvt 1 1\nvt 0.5 0\n' in (root/'top/mesh.obj').read_text()


if __name__ == '__main__':
    main()
