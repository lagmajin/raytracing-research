"""Run with python apps/ray_studio/check.py after building rt_render."""
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import OpenEXR

import engine
import viewport


def check():
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        scene = folder/'sample.rt'
        original = (engine.ROOT/'scenes/softbox_blocks.rt').read_text().replace('size 960 570','size 144 96')
        scene.write_text(original)
        opts = dict(backend='cpu',depth=3,spp=3,ev=0,progressive=True,guides=True,
                    mix='lamp',orbit=[10,5,1,0,0],sky='',sky_scale=1,lights={},
                    materials={'clay':'ggx .3 .6 .8 .25'},size=[144,96],
                    azimuth=10,elevation=15,key=12,fov=45)
        frames = []
        results = {}
        def collect(tag,data):
            if tag=='frame':
                frames.append(data[0])
            else:
                results[tag] = data
        engine.render(scene,opts,collect)
        assert frames==[1,3] and scene.read_text()==original
        assert viewport.project(results['proxy'],opts['orbit'],144,96).size==(144,96)
        passes = results['done']
        assert np.max(passes['Light'])>0
        np.testing.assert_allclose(passes['Light']+passes['Rest'],passes['Beauty'],atol=1e-5)
        path = folder/'frame.exr'
        engine.exr(path,passes)
        channels = OpenEXR.File(str(path)).channels()
        for name, rgb in passes.items():
            np.testing.assert_array_equal(channels['RGB' if name=='Beauty' else name].pixels,rgb)
        print('Ray Studio CPU progressive, camera, material, Light Mix and EXR check passed')


if __name__=='__main__':
    check()
