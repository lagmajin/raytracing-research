"""Photometric Light Mix integration on CPU or DXR, using synthetic profiles."""
import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from linking_cli import HEADER, LAMP, RECEIVER, near, read_pixel

ROOT = Path(__file__).resolve().parents[1]


def run(args):
    result = subprocess.run([str(x) for x in args], capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(f'{args}: {result.stdout}\n{result.stderr}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('mix', type=Path)
    parser.add_argument('renderer', type=Path)
    parser.add_argument('--dxr', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        # Nonuniform and asymmetric in azimuth as well as polar angle.
        # Azimuth is undefined at normal incidence, so its modulation vanishes
        # there instead of introducing a discontinuity at the pole.
        samples = [0.4 + .5 * gamma / 90 + .2 * math.sin(math.radians(gamma)) * math.cos(math.radians(azimuth))
                   for azimuth in range(360) for gamma in range(91)]
        (root/'profile.bin').write_bytes(struct.pack('<8sII', b'RTPHOT1', 360, 91) +
                                         struct.pack('<%df' % len(samples), *samples))
        (root/'alpha.pfm').write_bytes(b'Pf\n1 1\n-1.0\n'+struct.pack('<f',1))
        base = HEADER.replace('material lamp light 10 10 10', 'material lamp light 10 0 0')
        base += 'object receiver\n'+RECEIVER+'object key\n'+LAMP
        profile = 'photometry lamp profile.bin\n'

        def mix(name, scene, spp=8192):
            source = root/(name+'.rt'); source.write_text(scene, encoding='utf-8')
            output = root/name
            run([args.mix.resolve(), source, output, spp, 3421, 2,
                 *(['--light-mix'] if args.dxr else [])])
            meta=json.loads((output/'manifest.json').read_text(encoding='utf-8'))
            assert len(meta['lights'])==1 and meta['lights'][0]['rgb']==[10,0,0],meta
            return output

        def direct(name, scene, spp=8192):
            source=root/(name+'.rt'); source.write_text(scene,encoding='utf-8')
            output=root/(name+'.pfm')
            run([args.renderer.resolve(),source,output,spp,3421,2,'--camera-iid',
                 *(['--no-stats'] if args.dxr else [])])
            return read_pixel(output)

        def compose(folder,name,config=None):
            output=root/(name+'.pfm')
            cmd=[sys.executable,ROOT/'tools/light_mix_compose.py',folder,output]
            if config is not None:
                path=root/(name+'.json'); path.write_text(json.dumps(config),encoding='utf-8')
                cmd += ['--config',path]
            run(cmd)
            return read_pixel(output)

        # Compare identical geometry and seed with and without a nonconstant
        # distribution; a unit-white layer must retain the angular profile.
        reference=mix('reference',base)
        profiled=mix('profiled',base+profile)
        layer=read_pixel(profiled/'light_0000.pfm')
        uniform=read_pixel(reference/'light_0000.pfm')
        assert min(layer)>0 and max(abs(x-y) for x,y in zip(layer,uniform))>.0001,(layer,uniform)
        beauty=read_pixel(profiled/'beauty.pfm')
        assert near(compose(profiled,'default'),beauty,rtol=1e-5,atol=1e-7)
        assert near(beauty,direct('ordinary',base+profile),rtol=.03,atol=.0001)
        blue=compose(profiled,'blue',{'objects':{'key':[0,0,10]}})
        assert near(blue,(0,0,beauty[0]),rtol=1e-5,atol=1e-7),(blue,beauty)

        # Linked shadow filtering and opacity-map share the same basis.
        linked=base+profile+'light-link key include receiver\nopacity-map alpha.pfm\n'
        linked_mix=mix('linked',linked)
        linked_beauty=read_pixel(linked_mix/'beauty.pfm')
        assert min(read_pixel(linked_mix/'light_0000.pfm'))>0
        assert near(linked_beauty,direct('linked-direct',linked),rtol=.03,atol=.0001)
        assert near(compose(linked_mix,'linked-rebuilt'),linked_beauty,rtol=1e-5,atol=1e-7)
        blocked=mix('excluded',linked+'light-link key exclude receiver\n')
        assert max(abs(x) for x in read_pixel(blocked/'light_0000.pfm'))<1e-7

        # Direct visibility is not removed by excluding a receiver's NEE.
        visible=(base.replace('camera 0 0 4 0 0 0 0 1 0 .1',
                              'camera 2 0 4 2 0 2 0 1 0 .1')
                     .replace(LAMP,'quad lamp 1.8 -.2 2 .4 0 0 0 .4 0\n')+
                 profile+'light-link key exclude receiver\n')
        # Mix and ordinary rendering use different jitter sequences. A larger
        # sample count keeps this image comparison insensitive to noise.
        camera_mix=mix('camera',visible,8192)
        camera_beauty=read_pixel(camera_mix/'beauty.pfm')
        assert camera_beauty[0]>.1,camera_beauty
        assert near(compose(camera_mix,'camera-rebuilt'),camera_beauty,rtol=1e-5,atol=1e-7)
        camera_direct=direct('camera-direct',visible,8192)
        assert near(camera_beauty,camera_direct,rtol=.03,atol=.0001),(camera_beauty,camera_direct)

        # An ideal mirror reaches the profiled emitter via a delta path.
        mirror='''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material mirror mirror .9 .9 .9
material lamp light 10 0 0
object receiver
quad mirror -.9238795325 -1 .3826834324 1.847759065 0 -.7653668648 0 2 0
object key
'''+LAMP+profile+'light-link key exclude receiver\n'
        reflected=mix('mirror',mirror,256)
        mirror_beauty=read_pixel(reflected/'beauty.pfm')
        assert mirror_beauty[0]>.1,mirror_beauty
        assert near(compose(reflected,'mirror-rebuilt'),mirror_beauty,rtol=1e-5,atol=1e-7)
        assert near(mirror_beauty,direct('mirror-direct',mirror,256),rtol=.03,atol=.0001)
        print('photometric Light Mix passed')


if __name__=='__main__':
    main()
