"""Compare diffuse response under a constant environment with Mitsuba 3."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

try:
    import mitsuba as mi
    import numpy as np
except ImportError:
    raise SystemExit(77)


def main():
    mi.set_variant('scalar_rgb')
    transform=mi.ScalarTransform4f
    scene=mi.load_dict({
        'type':'scene',
        'integrator':{'type':'path','max_depth':3},
        'sensor':{'type':'perspective','fov':10,
                  'to_world':transform().look_at(origin=[0,0,4],target=[0,0,0],up=[0,1,0]),
                  'sampler':{'type':'independent','sample_count':32768},
                  'film':{'type':'hdrfilm','width':1,'height':1,'pixel_format':'rgb',
                          'rfilter':{'type':'box'}}},
        'surface':{'type':'rectangle','to_world':transform().scale([100,100,1]),
                   'bsdf':{'type':'diffuse','reflectance':{'type':'rgb','value':[.8,.8,.8]}}},
        'sky':{'type':'constant','radiance':{'type':'rgb','value':[1,1,1]}}})
    reference=mi.render(scene,spp=32768,seed=2027)
    expected=np.asarray(reference).reshape(-1)[:3].tolist()
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        source=folder/'scene.rt'
        output=folder/'result.pfm'
        source.write_text('size 1 1\ncamera 0 0 4 0 0 0 0 1 0 10\nmaterial base diffuse .8 .8 .8\nquad base -100 -100 0 200 0 0 0 200 0\nenv 1 1 1\n')
        subprocess.run([sys.argv[1],str(source),str(output),'32768','1099','2','--env-nee'],check=True,capture_output=True)
        actual=struct.unpack('<3f',output.read_bytes()[-12:])
        assert max(abs(x-y) for x,y in zip(actual,expected))<.025,(actual,expected)
        assert max(abs(x-.8) for x in expected)<.025,expected


if __name__=='__main__': main()
