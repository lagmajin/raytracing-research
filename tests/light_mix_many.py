"""Exercise Light Mix with many emitters and per-object light/shadow links.

Usage: python tests/light_mix_many.py <rt_light_mix|rt_dxr> [--dxr]
The 1x1 fixtures keep direct visibility and shadow visibility independent.
"""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMPOSER = ROOT / 'tools' / 'light_mix_compose.py'
HEADER = '''size 1 1
camera 0 0 4 0 0 0 0 1 0 .1
material matte diffuse .8 .8 .8
material lamp light 10 0 0
material dark diffuse .5 .5 .5
object receiver
quad matte -2 -2 0 4 0 0 0 4 0
'''
LAMP = 'quad lamp 1.8 .2 2 .4 0 0 0 -.4 0\n'


def scene(count, *, group=False, blockers=False, env=False):
    text = HEADER
    for i in range(count):
        text += f'object {"cluster" if group and i < 2 else "light" + str(i)}\n' + LAMP
    if blockers:
        text += ('object blocker\nquad dark .6 -.4 1 .8 0 0 0 .8 0\n'
                 'object blocker2\nquad dark .9 -.4 1.25 .8 0 0 0 .8 0\n')
    if env:
        text += 'env .1 .2 .3\n'
    return text


def invoke(cmd, ok=True):
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True)
    if (p.returncode == 0) != ok:
        raise AssertionError(f'{cmd}: exit={p.returncode}\n{p.stdout}\n{p.stderr}')
    return p


def pixel(path):
    h = path.read_bytes().split(b'\n', 3)
    assert len(h) == 4 and h[0] == b'PF' and h[1] == b'1 1', path
    return struct.unpack(('<' if float(h[2]) < 0 else '>') + '3f', h[3])


def close(a, b, tol=3e-6):
    assert all(abs(x-y) <= tol + tol*abs(y) for x, y in zip(a, b)), (a, b)


def add(*values):
    return tuple(sum(x) for x in zip(*values))


def scale(value, rgb):
    return tuple(x*y for x, y in zip(value, rgb))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('renderer', type=Path)
    parser.add_argument('--dxr', action='store_true')
    parser.add_argument('--direct-renderer', type=Path,
                        help='ordinary CPU renderer (DXR uses renderer itself)')
    args = parser.parse_args()
    renderer = args.renderer.resolve()
    direct_renderer = (renderer if args.dxr else
                       (args.direct_renderer.resolve() if args.direct_renderer else
                        renderer.with_name('rt_render' + renderer.suffix)))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)

        def render(name, source, spp=8192, ok=True):
            path = root / (name + '.rt')
            output = root / name
            path.write_text(source, encoding='utf-8')
            flags = ['--light-mix'] if args.dxr else []
            invoke([renderer, path, output, spp, 3421, 2, *flags], ok)
            return output

        def compose(folder, name, config=None, extra=(), ok=True):
            output = root / (name + '.pfm')
            cmd = [sys.executable, COMPOSER, folder, output]
            if config is not None:
                cfg = root / (name + '.json')
                cfg.write_text(json.dumps(config), encoding='utf-8')
                cmd += ['--config', cfg]
            invoke([*cmd, *extra], ok)
            return output

        def render_direct(name, source):
            path = root / (name + '.rt')
            output = root / (name + '.pfm')
            path.write_text(source, encoding='utf-8')
            invoke([direct_renderer, path, output, 32768, 3421, 2,
                    *(['--no-stats'] if args.dxr else [])])
            return pixel(output)

        def inspect(folder, count):
            manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
            assert len(manifest['lights']) == count
            layers = [pixel(folder / light['file']) for light in manifest['lights']]
            assert all(light['index'] == i for i, light in enumerate(manifest['lights']))
            return manifest, layers

        # More than four emitters, including several under one logical object.
        grouped = render('grouped', scene(8, group=True, env=True))
        manifest, layers = inspect(grouped, 8)
        assert [x['object'] for x in manifest['lights'][:2]] == ['cluster', 'cluster']
        assert all(min(layer) > 0 for layer in layers), layers
        rest = add(pixel(grouped / 'remainder.pfm'),pixel(grouped / 'environment.pfm'))
        assert min(rest) > 0, rest
        beauty = pixel(grouped / 'beauty.pfm')
        close(pixel(compose(grouped, 'default')), beauty)
        blue = pixel(compose(grouped, 'blue', {'objects': {'cluster': [0, 0, 10]}}))
        expected = add(rest, *(scale(layer, [0, 0, 10] if i < 2 else [10, 0, 0])
                               for i, layer in enumerate(layers)))
        close(blue, expected)
        assert blue[2] > beauty[2] and blue[0] < beauty[0], (beauty, blue)
        close(pixel(compose(grouped, 'off', {'lights': [[0, 0, 0]] * 8})), rest)
        frames = {'keyframes': [{'time': 0}, {'time': 1, 'lights': [[0, 0, 0]] * 8}]}
        midpoint = pixel(compose(grouped, 'midpoint', frames, ['--time', '.5']))
        close(midpoint, tuple((a+b)*.5 for a, b in zip(beauty, rest)))

        # Each excluded occluder is skipped individually, not all at once.
        blockers = scene(5, blockers=True)
        blockers += ('shadow-link light0 exclude blocker\n'
                     'shadow-link light1 exclude blocker\n'
                     'shadow-link light1 exclude blocker2\n')
        shadow = render('shadow', blockers)
        _, sl = inspect(shadow, 5)
        assert max(abs(x) for x in sl[0]) < 1e-7, sl
        assert min(sl[1]) > 0, sl
        assert all(max(abs(x) for x in layer) < 1e-7 for layer in sl[2:]), sl
        close(pixel(compose(shadow, 'shadow-compose')), pixel(shadow / 'beauty.pfm'))

        # Bit 32 of both masks must survive the GPU's two uint32 representation.
        # The first 32 linked groups reserve bits 0..31; unlinked emitters
        # no longer reserve mask bits merely by existing.
        lower_bits = ''.join(f'light-link light{i} include receiver\n' for i in range(32))
        high = render('high', scene(33) + lower_bits + 'light-link light32 exclude receiver\n')
        _, hl = inspect(high, 33)
        assert all(min(layer) > 0 for layer in hl[:32]), hl
        assert max(abs(x) for x in hl[32]) < 1e-7, hl[32]
        high_shadow = render('high-shadow', scene(33, blockers=True) + lower_bits +
                             'shadow-link light32 exclude blocker\n'
                             'shadow-link light32 exclude blocker2\n')
        _, hs = inspect(high_shadow, 33)
        assert all(max(abs(x) for x in layer) < 1e-7 for layer in hs[:32]), hs
        assert min(hs[32]) > 0, hs[32]
        close(pixel(compose(high_shadow, 'high-shadow-compose')), pixel(high_shadow / 'beauty.pfm'))

        # A delta mirror path still sees an emitter when direct lighting on the
        # mirror is excluded.  This is a distinct contribution from NEE.
        mirror = '''size 1 1
camera 0 0 4 0 0 0 0 1 0 .01
material mirror mirror .9 .9 .9
material lamp light 10 0 0
object receiver
quad mirror -.9238795325 -1 .3826834324 1.847759065 0 -.7653668648 0 2 0
'''
        for i in range(5):
            mirror += f'object light{i}\n' + LAMP
            mirror += f'light-link light{i} exclude receiver\n'
        reflected = render('reflected', mirror, spp=128)
        _, reflected_layers = inspect(reflected, 5)
        assert sum(layer[0] for layer in reflected_layers) > .1, reflected_layers
        close(pixel(compose(reflected, 'reflected-compose')), pixel(reflected / 'beauty.pfm'))

        # An unlinked group beyond 64 emitters remains active, and still
        # casts ordinary shadow rays when another group has a linking rule.
        rule = 'light-link light0 include receiver\n'
        big = render('unlinked-65', scene(65) + rule)
        _, big_layers = inspect(big, 65)
        assert min(big_layers[64]) > 0, big_layers[64]
        big_blocked = render('unlinked-65-blocked', scene(65, blockers=True) + rule)
        _, blocked_layers = inspect(big_blocked, 65)
        assert max(abs(x) for x in blocked_layers[64]) < 1e-7, blocked_layers[64]

        # Explicitly link 130 distinct groups so both word boundaries are
        # exercised. light129 has two emitter primitives sharing one object.
        # Include then exclude checks precedence on both sides of each boundary.
        wide_base = scene(130) + 'object light129\n' + LAMP
        wide_rules = ''.join(f'light-link light{i} include receiver\n' for i in range(130))
        disabled = (62, 64, 127, 129)
        wide_rules += ''.join(f'light-link light{i} exclude receiver\n' for i in disabled)
        wide = render('explicit-130', wide_base + wide_rules, spp=32768)
        wide_manifest, wl = inspect(wide, 131)
        for index in (62, 63, 64, 65, 126, 127, 128, 129, 130):
            should_be_zero = index in disabled or index == 130
            if should_be_zero:
                assert max(abs(x) for x in wl[index]) < 1e-7, (index, wl[index])
            else:
                assert min(wl[index]) > 0, (index, wl[index])
        assert [x['object'] for x in wide_manifest['lights'][-2:]] == ['light129', 'light129']
        close(pixel(compose(wide, 'explicit-130-compose')), pixel(wide / 'beauty.pfm'))

        # Keep all receivers enabled, and selectively ignore two blockers for
        # groups straddling both 64-bit words. Other groups remain shadowed.
        wide_shadow_base = scene(130, blockers=True) + 'object light129\n' + LAMP
        wide_shadow_rules = ''.join(f'light-link light{i} include receiver\n' for i in range(130))
        unshadowed = (63, 64, 65, 127, 128, 129)
        wide_shadow_rules += ''.join(
            f'shadow-link light{i} include blocker\n'
            f'shadow-link light{i} include blocker2\n'
            f'shadow-link light{i} exclude blocker\n'
            f'shadow-link light{i} exclude blocker2\n' for i in unshadowed)
        wide_shadow = render('explicit-130-shadow', wide_shadow_base + wide_shadow_rules, spp=32768)
        _, ws = inspect(wide_shadow, 131)
        for index in (62, 63, 64, 65, 66, 126, 127, 128, 129, 130):
            if index in unshadowed or index == 130:
                assert min(ws[index]) > 0, (index, ws[index])
            else:
                assert max(abs(x) for x in ws[index]) < 1e-7, (index, ws[index])
        close(pixel(compose(wide_shadow, 'explicit-130-shadow-compose')),
              pixel(wide_shadow / 'beauty.pfm'))

        # Exercise the normal renderers independently of Light Mix, isolating
        # the first light after bit 63. All 130 groups remain explicitly linked.
        only_64 = ''.join(f'light-link light{i} include receiver\n' for i in range(130))
        only_64 += ''.join(f'light-link light{i} exclude receiver\n' for i in range(130) if i != 64)
        direct_lit = render_direct('direct-130-lit', wide_base + only_64)
        direct_off = render_direct('direct-130-off', wide_base + only_64 +
                                   'light-link light64 exclude receiver\n')
        direct_blocked = render_direct('direct-130-blocked', wide_shadow_base + only_64)
        direct_unshadowed = render_direct('direct-130-unshadowed', wide_shadow_base + only_64 +
                                          'shadow-link light64 exclude blocker\n'
                                          'shadow-link light64 exclude blocker2\n')
        assert direct_lit[0] > .005, direct_lit
        assert max(abs(x) for x in direct_off) < 1e-7, direct_off
        assert max(abs(x) for x in direct_blocked) < 1e-7, direct_blocked
        assert direct_unshadowed[0] > .005, direct_unshadowed

        compose(grouped, 'bad-object', {'objects': {'missing': [1, 1, 1]}}, ok=False)
        compose(grouped, 'bad-count', {'lights': [[1, 1, 1]]}, ok=False)
        compose(grouped, 'bad-color', {'objects': {'cluster': [-1, 1, 1]}}, ok=False)
        compose(grouped, 'bad-float32', {'objects': {'cluster': [1e308, 1e308, 1e308]}}, ok=False)
        sentinel = root / 'existing.pfm'
        sentinel.write_bytes(b'keep')
        invoke([sys.executable, COMPOSER, grouped, sentinel], ok=False)
        assert sentinel.read_bytes() == b'keep'
        render('bad-link', scene(5) + 'light-link light4 exclude missing\n', spp=1, ok=False)
        print('many-light Light Mix and linking integration checks passed')


if __name__ == '__main__':
    main()
