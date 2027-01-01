"""GPU energy regression: red/green mesh behind the camera, blue analytic lamp."""
from pathlib import Path
import sys
import tempfile

import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'apps/ray_studio'), str(root/'tools')]
from resident import Resident


def check(scene, api, albedo):
    # A unit radiance plane fills the diffuse hemisphere except for a tiny
    # grazing strip. The blue point at distance 2 has intensity 4*pi.
    scene.write_text(f"""size 128 96
camera 0 0 1 0 0 0 0 1 0 2
material wall diffuse {albedo} {albedo} {albedo}
material emitStudio0 materialx source.mtlx radiance
env 0 0 0
triangle wall -3 -3 0 9 0 0 0 9 0
triangle emitStudio0 -2000 -2000 3 0 6000 0 6000 0 0
""")
    scene.with_suffix('.wfl').write_text("""2 0 1
0 0 2 1 0 0 0 0 0 0 0 0 0 0 6.283185307 0
0 0 2 1 0 0 0 0 0 0 0 0 0 0 6.283185307 0
""")
    renderer = Resident()
    try:
        renderer.begin(scene, dict(backend=api, depth=3),api,16)
        image = renderer.draw([0]*5,4,lambda *_:None)
        measured = image.mean(axis=(0,1),dtype=np.float64)
        print(api, albedo, measured,flush=True)
        np.testing.assert_allclose(measured, [albedo, albedo*.5, albedo],atol=.002,rtol=0)
    finally:
        renderer.close()


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d/'source.mtlx').write_text('<materialx version="1.38"><constant name="radiance" type="color3"><input name="value" type="color3" value="1,0.5,0"/></constant></materialx>')
        for api in ('dxr','vulkan'):
            for idx, rho in enumerate((.25,.8)):
                check(d/f'wall{idx}.rt',api,rho)
