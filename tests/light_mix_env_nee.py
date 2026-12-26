"""CPU Light Mix environment NEE integration and layer reconstruction."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def pixel(path):
    magic, size, scale, data = path.read_bytes().split(b'\n', 3)
    assert magic == b'PF' and size == b'1 1' and float(scale) == -1
    return struct.unpack('<3f', data)


def run(command, ok=True):
    result = subprocess.run([str(x) for x in command], capture_output=True, text=True)
    if (result.returncode == 0) != ok:
        raise AssertionError(f'{command}: {result.stdout}\n{result.stderr}')
    return result


def main():
    exe = Path(sys.argv[1]).resolve()
    dxr = '--dxr' in sys.argv[2:]
    flags = ['--light-mix'] if dxr else []
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = root/'scene.rt'
        scene = '''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material matte diffuse .8 .8 .8
material lamp light 5 0 0
object receiver
quad matte -2 -2 0 4 0 0 0 4 0
object key
quad lamp 10 0 2 1 0 0 0 -1 0
env 1 1 1
light-link key exclude receiver
'''
        source.write_text(scene, encoding='utf-8')
        output = root/'mix'
        run([exe, source, output, '16384', '1234', '2', '--env-nee', *flags])
        meta = json.loads((output/'manifest.json').read_text(encoding='utf-8'))
        assert meta['environment_nee'] is True and meta['format'] == 'rt-light-mix-v2'
        environment = pixel(output/'environment.pfm')
        beauty = pixel(output/'beauty.pfm')
        remainder = pixel(output/'remainder.pfm')
        layer = pixel(output/meta['lights'][0]['file'])
        assert all(abs(v-.8) < .03 for v in environment), environment
        assert all(abs(v) < 1e-7 for v in layer+remainder), (layer, remainder)
        assert all(abs(x-y) < 1e-6 for x,y in zip(beauty,environment)), (beauty,environment)
        config=root/'config.json'
        config.write_text(json.dumps({'environment':[.25,.5,2]}), encoding='utf-8')
        recomposed=root/'composed.pfm'
        run([sys.executable,ROOT/'tools/light_mix_compose.py',output,recomposed,'--config',config])
        assert all(abs(x-y*z)<1e-6 for x,y,z in zip(pixel(recomposed),environment,(.25,.5,2)))
        # A constant HDR map with scale 2 has the independent Lambertian
        # solution 0.8 * 2 = 1.6, irrespective of its sampling resolution.
        (root/'uniform.pfm').write_bytes(b'PF\n4 2\n-1.0\n'+struct.pack('<24f',*([1.0]*24)))
        source.write_text(scene.replace('env 1 1 1','envmap uniform.pfm 2'),encoding='utf-8')
        mapped=root/'mapped'
        run([exe,source,mapped,'16384','1234','2','--env-nee',*flags])
        assert all(abs(v-1.6)<.06 for v in pixel(mapped/'environment.pfm'))
        (root/'opaque.pfm').write_bytes(b'Pf\n1 1\n-1.0\n'+struct.pack('<f',1))
        source.write_text(scene+'opacity-map opaque.pfm\n',encoding='utf-8')
        alpha=root/'alpha'
        run([exe,source,alpha,'16384','1234','2','--env-nee',*flags])
        assert all(abs(v-.8)<.03 for v in pixel(alpha/'environment.pfm'))
        if dxr:
            # Ordinary DXR (no Light Mix) uses the same environment MIS.
            direct=root/'direct.pfm'
            run([exe,source,direct,'16384','1234','2','--env-nee'])
            assert all(abs(v-.8)<.03 for v in pixel(direct)), pixel(direct)
            unsupported=root/'unsupported.pfm'
            run([exe,source,unsupported,'1','1','2','--env-nee','--light-sampling','power'],ok=False)
            assert not unsupported.exists()
        no_env=root/'no-env.rt'
        no_env.write_text(scene.replace('env 1 1 1\n',''),encoding='utf-8')
        run([exe,no_env,root/'invalid','1','1','2','--env-nee',*flags],ok=False)
        assert not (root/'invalid').exists()
        run([exe,source,root/'unknown','1','1','2','--unknown',*flags],ok=False)
        assert not (root/'unknown').exists()
        print('CPU Light Mix environment NEE passed')


if __name__=='__main__':
    main()
