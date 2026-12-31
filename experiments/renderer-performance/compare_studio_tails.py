"""Compare linear Studio RGB to a fixed reference and audit resolve energy."""
import argparse
from pathlib import Path
import json

import numpy as np
import OpenEXR


def rgb(path):
    with OpenEXR.File(str(path)) as file:
        image = file.channels()['RGB'].pixels.astype(np.float64)
    if image.ndim != 3 or image.shape[-1] != 3 or not np.isfinite(image).all():
        raise ValueError(f'Expected finite linear RGB at {path}')
    return image


def metrics(image, reference, raw):
    if image.shape != reference.shape or image.shape != raw.shape:
        raise ValueError('Mismatched film dimensions')
    diff = image - reference
    delta = (image - raw).mean(axis=(0, 1))
    return dict(mae=float(np.abs(diff).mean()), rmse=float(np.sqrt(np.mean(diff**2))),
                max_channel=float(image.max()),
                excess_over_one=int(np.count_nonzero(diff.max(axis=2) > 1)),
                mean_channel_drift=delta.tolist(),
                left_third_blue=float(image[:, :image.shape[1]//3, 2].mean()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('beauty_dir', type=Path)
    parser.add_argument('transport_dir', type=Path)
    args = parser.parse_args()
    ref = rgb(args.reference)
    results = {api: metrics(rgb(args.beauty_dir / (api + '.exr')), ref,
                            rgb(args.transport_dir / api / 'Beauty.exr'))
               for api in ('dxr', 'vulkan')}
    print(json.dumps(results, indent=2))
