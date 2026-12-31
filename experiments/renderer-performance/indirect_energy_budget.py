"""Partition signed indirect Y by fixed reference masks, normalized by film area."""
import argparse
from pathlib import Path

import numpy as np
import OpenEXR

from compare_emission_guides import read_rgb
from compare_studio_transport import cycles


def luminance(rgb):
    if not np.isfinite(rgb).all():
        raise ValueError('Expected finite radiance')
    return rgb @ [.2126, .7152, .0722]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('--layer', required=True)
    parser.add_argument('captures', nargs='+', type=Path)
    args = parser.parse_args()
    with OpenEXR.File(str(args.reference)) as file:
        ref = luminance(cycles(file, args.layer)[2])
    lo, hi = np.quantile(ref, [.90, .99])
    masks = {'bottom90': ref <= lo, '90-99': (ref > lo) & (ref <= hi), 'top1': ref > hi}
    print('capture region pixels reference_Y studio_Y signed_delta_Y')
    for folder in args.captures:
        indirect = np.zeros_like(ref)
        for name in ('aov_bounced', 'indirect_emission'):
            y = luminance(read_rgb(folder / (name + '.exr')))
            if y.shape != ref.shape:
                raise ValueError('Mismatched film dimensions')
            indirect += y
        for region, mask in masks.items():
            expected = ref[mask].sum() / ref.size
            actual = indirect[mask].sum() / ref.size
            print(folder, region, mask.sum(), expected, actual, actual - expected)


if __name__ == '__main__':
    main()
