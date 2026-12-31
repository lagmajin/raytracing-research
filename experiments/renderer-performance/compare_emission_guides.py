"""Fixed Cycles masks for comparing Studio emission guide experiments."""
import argparse
from pathlib import Path

import numpy as np
import OpenEXR

from compare_studio_transport import cycles


def read_rgb(path):
    with OpenEXR.File(str(path)) as file:
        return file.channels()['RGB'].pixels.astype(np.float64)


def report(folder, target, masks):
    explicit = read_rgb(folder/'aov_bounced.exr')
    emission = read_rgb(folder/'indirect_emission.exr')
    if any(x.shape != target.shape or not np.isfinite(x).all() for x in (explicit, emission)):
        raise ValueError('Expected matching finite transport layers')
    error = explicit + emission - target
    for name, mask in masks.items():
        if not mask.any():
            continue
        active = np.count_nonzero(emission[mask].max(axis=1) > 0)
        print(folder, name, int(mask.sum()), active, np.mean(abs(error[mask])),
              np.sqrt(np.mean(error[mask]**2)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('--layer', required=True)
    parser.add_argument('captures', nargs='+', type=Path)
    args = parser.parse_args()
    target = cycles(OpenEXR.File(str(args.reference)), args.layer)[2]
    if not np.isfinite(target).all():
        raise ValueError('Nonfinite Cycles reference')
    y = target @ [.2126, .7152, .0722]
    cut = np.quantile(y, .90)
    masks = {'all': np.ones_like(y, bool), 'upper': y > cut, 'rest': y <= cut}
    print('folder mask pixels nonzero_emission_pixels indirect_MAE indirect_RMSE')
    for root in args.captures:
        for api in ('dxr', 'vulkan'):
            report(root/api, target, masks)
