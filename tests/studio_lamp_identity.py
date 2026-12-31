"""Regression for Studio two-trial light selection. Add --full-hd for larger queues."""
import argparse
from pathlib import Path
import os
import sys
import tempfile

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'apps/ray_studio'), str(ROOT/'tools')]
import resident


def check(root, full_hd):
    scene = root/'lamps.rt'
    size = '1920 1080' if full_hd else '128 96'
    scene.write_text(f"""size {size}
camera 0 0 3 0 0 0 0 1 0 45
material panel diffuse .5 .5 .5
material strand1 hair .3 .1 .05 transmit .4 .4 .4
env 0 0 0
triangle panel -8 -8 0 20 0 0 0 20 0
obj strand1 fiber.obj
""")
    # The native Studio route requires a strand suffix. Place it behind
    # the opaque receiver, outside every segment to the three lights.
    (root/'fiber.obj').write_text("v 0 0 -1\nv .01 0 -1\nv 0 1 -1\nf 1 2 3\n")
    scene.with_suffix('.wfl').write_text("""3 0 3
-1 1 2 1 0 0 0 0 0 0 0 0 2 0 0 0
0 1 2 1 0 0 0 0 0 0 0 0 0 1 0 0
1 1 2 1 0 0 0 0 0 0 0 0 0 0 3 0
""")
    for api in ('dxr', 'vulkan'):
        for spp in (8, 9):  # two proposals and the one-proposal control
            folder = root/f'{api}-{spp}'
            folder.mkdir()
            layers = resident.transport(scene, folder, dict(backend=api, depth=3), spp)
            lamps = [layers[f'light{i+1}'] for i in range(3)]
            for i, rgb in enumerate(lamps):
                assert np.isfinite(rgb).all() and rgb[:, :, i].mean() > 0
                assert not np.any(np.delete(rgb, i, axis=2)), (api, spp, i)
            np.testing.assert_allclose(sum(lamps), layers['Beauty'], rtol=1e-5, atol=1e-6)
            print(api, spp, 'lamp channels isolated')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full-hd', action='store_true')
    args = parser.parse_args()
    for key in ('RT_STUDIO_LINEAR', 'RT_STUDIO_SINGLE'):
        os.environ.pop(key, None)
    with tempfile.TemporaryDirectory() as temp:
        check(Path(temp), args.full_hd)
