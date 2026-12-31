"""Compare terminal ray counts or split indirect light from matched ablations."""
import argparse
from pathlib import Path
import sys

import numpy as np
import OpenEXR

from compare_emission_guides import read_rgb
from compare_studio_transport import cycles, measure


def counts(path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    from pfm import read_pfm
    rgb = read_pfm(str(path))
    if not np.isfinite(rgb).all() or (rgb < 0).any() or (rgb != np.floor(rgb)).any():
        raise ValueError('Use the counter-only WF_TERMINAL_AUDIT capture')
    before, sampled, after = rgb.transpose(2, 0, 1)
    if not before.any() or (before < after).any() or (sampled > before).any() or (before-after > sampled).any():
        raise ValueError('Invalid terminal counts')
    print(path, 'eligible, roulette, retained', *rgb.sum((0, 1), dtype=np.int64),
          'fraction saved', 1-after.sum()/before.sum())


def partition(args):
    def indirect(path):
        with OpenEXR.File(str(path)) as file:
            return measure(cycles(file, args.layer)[2])

    full, area, dark = map(indirect, [args.full, args.area, args.dark])
    reference = np.array([dark, area-dark, full-area])
    print('source emission area point')
    print('Cycles', *reference)
    for api in ('dxr', 'vulkan'):
        a = measure(read_rgb(args.studio_area / api / 'aov_bounced.exr'))
        b = measure(read_rgb(args.studio_full / api / 'aov_bounced.exr'))
        emission = measure(read_rgb(args.studio_full / api / 'indirect_emission.exr'))
        parts = np.array([emission, a, b-a])
        print(api, *parts, 'signed differences', *(parts-reference))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('counts').add_argument('films', nargs='+', type=Path)
    p = commands.add_parser('partition')
    for name in ('full', 'area', 'dark', 'studio_full', 'studio_area'):
        p.add_argument(name, type=Path)
    p.add_argument('--layer', required=True)
    args = parser.parse_args()
    if args.command == 'counts':
        for film in args.films:
            counts(film)
    else:
        partition(args)
