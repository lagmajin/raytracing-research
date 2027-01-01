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


def check(root, full_hd, hair):
    root.mkdir()
    scene = root/'lamps.rt'
    size = '1920 1080' if full_hd else '128 96'
    geometry = f"""size {size}
camera 0 0 3 0 0 0 0 1 0 45
material panel diffuse .5 .5 .5
env 0 0 0
triangle panel -8 -8 0 20 0 0 0 20 0
"""
    if hair:
        # Outside every segment to the lamps, behind the opaque panel.
        geometry += "material strand1 hair .3 .1 .05 transmit .4 .4 .4\nobj strand1 fiber.obj\n"
        (root/'fiber.obj').write_text("v 0 0 -1\nv .01 0 -1\nv 0 1 -1\nf 1 2 3\n")
    scene.write_text(geometry)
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
            print(api, spp, root.name, 'lamp channels isolated')


def check_diffuse_map(root):
    # A white multiplier on an ordinary color texture is not an emission atlas.
    scene = root/'color.rt'
    board = (root/'plain'/'lamps.rt').read_text().replace(
        'diffuse .5 .5 .5', 'diffuse 1 1 1\nalbedo-map panel color.pfm')
    scene.write_text(board)
    with (root/'color.pfm').open('wb') as f:
        f.write(b'PF\n8 8\n-1.0\n')
        np.full((8, 8, 3), .5, dtype='<f4').tofile(f)
    scene.with_suffix('.wfl').write_text('1 0 3\n0 0 1 2 0 0 0 0 0 0 0 0 1 1 1 0\n')
    for api in ('dxr', 'vulkan'):
        folder = root/'color'/api
        folder.mkdir(parents=True)
        layers = resident.transport(scene, folder, dict(backend=api, depth=3), 8)
        np.testing.assert_allclose(layers['Beauty'], layers['light1'], atol=1e-6)
        np.testing.assert_allclose(layers['Beauty'], .5/np.pi, atol=.002)
        print(api, 'ordinary white-tinted texture does not emit')


def check_portal(root):
    # Camera looks down -Z. The rear panel emits 1, the portal emits 4.
    for name, level in [('rear', 1), ('sky', 4)]:
        (root/(name+'.mtlx')).write_text(
            '<materialx version="1.38"><constant name="radiance" type="color3">'
            f'<input name="value" type="color3" value="{level},{level},{level}"/>'
            '</constant></materialx>')
    with (root/'sky.pfm').open('wb') as f:
        f.write(b'PF\n8 8\n-1.0\n')
        np.ones((8, 8, 3), dtype='<f4').tofile(f)
    for name, tag, front, cap, expected in [
        ('front', 'skyStudio1', True, 0, 1),
        ('thin_gap', 'skyStudio1', True, 0, 1),
        ('back', 'skyStudio1', False, 0, 4),
        ('hidden', 'skyHidden1', False, 0, 1),
        ('limit', 'skyStudio1', False, -6, 2),
    ]:
        scene = root/(name+'.rt')
        edges = '20 0 0 0 20 0' if front else '0 20 0 20 0 0'
        rear_z = .999995 if name == 'thin_gap' else 0
        scene.write_text(f"""size 128 96
camera 0 0 3 0 0 0 0 1 0 45
env 0 0 0
material rear materialx rear.mtlx radiance
material {tag} materialx sky.mtlx radiance
albedo-map {tag} sky.pfm
triangle {tag} -8 -8 1 {edges}
triangle rear -8 -8 {rear_z} 20 0 0 0 20 0
""")
        scene.with_suffix('.wfl').write_text(f"""2 0 3
0 0 1 2 0 0 0 0 0 0 0 0 1 1 1 0
0 0 1 2 0 0 0 {cap} 0 0 0 0 1 1 1 0
""")
        for api in ('dxr', 'vulkan'):
            folder = root/name/api
            folder.mkdir(parents=True)
            layers = resident.transport(scene, folder, dict(backend=api, depth=3), 8)
            np.testing.assert_allclose(layers['Beauty'], expected, atol=1e-5)
            print(api, name, 'portal verified')


def check_sun(root):
    # For a uniform disk centered on the normal, integral cos(theta) dw
    # equals pi*sin(radius)^2. The WFL energy is normal irradiance.
    board = (root/'plain'/'lamps.rt').read_text()
    for name, kind, radius, blocker in (
        ('delta', 2, 0, False), ('disk', 2, .2, False),
        ('blocked', 2, 0, True), ('shadowless', 6, 0, True),
    ):
        scene = root/(name+'.rt')
        scene.write_text(board + ('triangle panel -8 -8 4 0 20 0 20 0 0\n' if blocker else ''))
        scene.with_suffix('.wfl').write_text(
            f'1 0 3\n0 0 1 {kind} 0 0 0 0 0 0 0 0 1 1 1 {radius}\n')
        for api in ('dxr', 'vulkan'):
            folder = root/name/api
            folder.mkdir(parents=True)
            layers = resident.transport(scene, folder, dict(backend=api, depth=3), 8)
            expected = 0 if name == 'blocked' else .5 / np.pi
            # The diffuse blocker can still return indirect energy.
            np.testing.assert_allclose(layers['aov_direct'], expected, atol=2e-6, rtol=0)
            print(api, name, 'sun irradiance verified')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--full-hd', action='store_true')
    args = parser.parse_args()
    for key in ('RT_STUDIO_LINEAR', 'RT_STUDIO_SINGLE'):
        os.environ.pop(key, None)
    with tempfile.TemporaryDirectory() as temp:
        for hair in (False, True):
            check(Path(temp)/('strand' if hair else 'plain'), args.full_hd, hair)
        if not args.full_hd:
            check_sun(Path(temp))
            check_diffuse_map(Path(temp))
            check_portal(Path(temp))
