"""Check independently accumulated emission bins. Requires RT_STUDIO_EMISSION_AUDIT."""
import argparse
from pathlib import Path
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'apps' / 'ray_studio'))
import resident


def audit(scene, backend, spp, depth, roi):
    count = int(scene.with_suffix('.wfl').read_text().split()[0])
    if count < 10:
        raise ValueError('Emission audit needs ten or more explicit lights')
    with tempfile.TemporaryDirectory() as tmp:
        layers = resident.transport(scene, Path(tmp), dict(backend=backend, depth=depth), spp)
        h, w = layers['Beauty'].shape[:2]
        x, y, width, height = roi or (0, 0, w, h)
        if min(x, y) < 0 or min(width, height) <= 0 or x+width > w or y+height > h:
            raise ValueError('Invalid image region')
        region = np.s_[y:y+height, x:x+width]
        stack = np.memmap(Path(tmp)/'transport.pfm.layers', dtype='<f4', mode='r',
                          shape=(count+3, h, w, 4))
        bins = stack[6:10, :, :, 3].astype(np.float64)
        del stack
        for key in ('Beauty', 'transport_direct', 'transport_indirect', 'camera_emission'):
            luminance = layers[key] @ [.2126, .7152, .0722]
            print(key, luminance.mean(), luminance[region].mean())
        for name, plane in zip(('direct_other', 'direct_transmit', 'indirect_other',
                                'indirect_transmit'), bins):
            print(name, plane[region].mean())
        # Check the entire frame even when reporting a crop. A discrepancy can
        # also mean the default solar diagnostic shader was loaded by mistake.
        direct = layers['transport_direct'] - layers['aov_direct']
        indirect = layers['indirect_emission']
        for name, rgb, measured in [('direct', direct, bins[0]+bins[1]),
                                    ('indirect', indirect, bins[2]+bins[3])]:
            reference = rgb @ [.2126, .7152, .0722]
            print(name, 'max absolute Y residual', np.abs(measured-reference).max())
            np.testing.assert_allclose(measured, reference, rtol=5e-5, atol=2e-5,
                                       equal_nan=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('backend', choices=('dxr', 'vulkan'))
    parser.add_argument('--spp', type=int, default=48)
    parser.add_argument('--depth', type=int, default=5)
    parser.add_argument('--roi', nargs=4, type=int, metavar=('X','Y','W','H'))
    args = parser.parse_args()
    audit(args.scene.resolve(), args.backend, args.spp, args.depth, args.roi)
